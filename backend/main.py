import logging
import time
import shutil
import zipfile
import uuid
import requests
import re
from urllib.parse import urlparse
from pathlib import Path

from backend.services.change_history_service import (
    get_change_history,
    get_change_details,
    undo_last_change,
    revert_change_file,
)


from fastapi import FastAPI, UploadFile, File, HTTPException

from backend.config import REPOSITORIES_DIR
from backend.models.api_models import (
    RepositoryQuestion,
    GitHubRepositoryImport
)
from backend.services.repository_service import extract_repository
from backend.services.file_tracking_service import (
    create_baseline,
    get_file_changes
)
from backend.services.repository_registry import (
    initialize_registry,
    register_repository,
    get_repository,
    list_repositories,
    mark_repository_indexed,
    mark_repository_unindexed
)
from backend.services.indexing_service import index_repository
from backend.services.qa_service import answer_repository_question
from backend.services.structural_query import (
    find_symbol,
    find_symbol_exact,
    find_direct_callers,
    find_all_callers,
    trace_calls,
    analyze_impact,
    format_impact_report
)
from backend.core.model_runtime import (
    get_embedding_model,
    get_llm
)



from backend.models.api_models import (
    CodeChangeRequest,
    CodeProposalRequest,
    CodeApplyRequest
)
from backend.services.coding_agent_service import plan_code_changes
from backend.services.ai_change_operations import (
    generate_code_changes as generate_ai_proposals,
    apply_code_changes as apply_ai_proposals
)

from backend.models.api_models import RepositoryExecutionRequest
from backend.services.execution_service import run_repository_task

logger = logging.getLogger(__name__)


# Pending proposals are stored server-side.
# They expire after 30 minutes and are single-use.
_PENDING_CODE_PROPOSALS = {}
PROPOSAL_TTL_SECONDS = 1800


def purge_expired_code_proposals():
    now = time.time()

    expired = [
        proposal_id
        for proposal_id, item in _PENDING_CODE_PROPOSALS.items()
        if now - item["created_at"] > PROPOSAL_TTL_SECONDS
    ]

    for proposal_id in expired:
        _PENDING_CODE_PROPOSALS.pop(proposal_id, None)




app = FastAPI(
    title="AI Codebase Engineer",
    description="Explore, understand and work with software repositories.",
    version="0.2.0"
)

initialize_registry()


def require_repository(repository_id: str):
    repository = get_repository(repository_id)

    if repository is None:
        raise HTTPException(404, "Repository not found.")

    if not Path(repository["repository_path"]).is_dir():
        raise HTTPException(
            404,
            "Repository files are missing from the server."
        )

    return repository


def require_indexed_repository(repository_id: str):
    repository = require_repository(repository_id)

    if not repository["indexed"]:
        raise HTTPException(
            400,
            "Repository has not been indexed yet. Call the index endpoint first."
        )

    return repository




# ---------------------------------------------------------
# Repository File Browser (Phase 5)
# ---------------------------------------------------------

IGNORED_DIRECTORIES = {
    ".git", ".venv", "venv", "__pycache__",
    "node_modules", ".idea", ".pytest_cache"
}

SENSITIVE_FILENAMES = {
    ".env",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "service-account.json"
}

SENSITIVE_EXTENSIONS = {
    ".pem", ".key", ".p12", ".pfx"
}

MAX_FILE_READ_SIZE = 1024 * 1024  # 1 MB


def resolve_repository_path(repository, relative_path=""):
    root = Path(repository["repository_path"]).resolve()
    target = (root / relative_path).resolve()

    try:
        target.relative_to(root)
    except ValueError:
        raise HTTPException(403, "Access outside repository is forbidden.")

    return root, target


def is_sensitive_file(path):
    name = path.name.lower()

    if name in SENSITIVE_FILENAMES:
        return True

    if name.startswith(".env.") and name != ".env.example":
        return True

    if path.suffix.lower() in SENSITIVE_EXTENSIONS:
        return True

    return False


@app.get("/repositories/{repository_id}/files")
def list_repository_files(repository_id: str, path: str = ""):
    repository = require_repository(repository_id)
    root, directory = resolve_repository_path(repository, path)

    if not directory.exists() or not directory.is_dir():
        raise HTTPException(404, "Directory not found.")

    results = []

    for item in sorted(directory.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
        if item.name in IGNORED_DIRECTORIES:
            continue

        if item.is_symlink():
            continue

        if is_sensitive_file(item):
            continue

        relative = item.relative_to(root).as_posix()

        results.append({
            "name": item.name,
            "path": relative,
            "type": "directory" if item.is_dir() else "file",
            "size": item.stat().st_size if item.is_file() else None
        })

    return {
        "repository_id": repository_id,
        "path": path,
        "items": results
    }


@app.get("/repositories/{repository_id}/file-content")
def get_repository_file_content(repository_id: str, path: str):
    repository = require_repository(repository_id)
    root, file_path = resolve_repository_path(repository, path)

    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(404, "File not found.")

    if file_path.is_symlink() or is_sensitive_file(file_path):
        raise HTTPException(403, "Access to this file is forbidden.")

    if file_path.stat().st_size > MAX_FILE_READ_SIZE:
        raise HTTPException(413, "File exceeds the 1 MB reading limit.")

    try:
        content = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise HTTPException(415, "Binary or non-UTF-8 files cannot be displayed.")

    if "\\x00" in content:
        raise HTTPException(415, "Binary files cannot be displayed.")

    return {
        "repository_id": repository_id,
        "path": file_path.relative_to(root).as_posix(),
        "content": content,
        "size": file_path.stat().st_size
    }


@app.put("/repositories/{repository_id}/file-content")
def save_repository_file(repository_id: str, request: dict):
    repository = require_repository(repository_id)

    path = request.get("path")
    content = request.get("content")

    if not isinstance(path, str) or not path.strip():
        raise HTTPException(400, "A valid file path is required.")

    if not isinstance(content, str):
        raise HTTPException(400, "File content must be text.")

    if len(content.encode("utf-8")) > MAX_FILE_READ_SIZE:
        raise HTTPException(413, "File exceeds the 1 MB save limit.")

    root, file_path = resolve_repository_path(repository, path)

    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(404, "Existing file not found.")

    if file_path.is_symlink() or is_sensitive_file(file_path):
        raise HTTPException(403, "Modifying this file is forbidden.")

    try:
        file_path.write_text(content, encoding="utf-8")
    except OSError:
        raise HTTPException(500, "Could not save the file.")

    return {
        "repository_id": repository_id,
        "path": file_path.relative_to(root).as_posix(),
        "message": "File saved successfully.",
        "size": file_path.stat().st_size
    }



def validate_file_operation_path(root, relative_path):
    relative = Path(relative_path)

    if relative.is_absolute() or ".." in relative.parts:
        raise HTTPException(403, "Invalid repository path.")

    current = root

    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise HTTPException(403, "Symlink access is forbidden.")

    return current


@app.post("/repositories/{repository_id}/files")
def create_repository_file(repository_id: str, request: dict):
    repository = require_repository(repository_id)

    path = request.get("path")
    content = request.get("content", "")

    if not isinstance(path, str) or not path.strip():
        raise HTTPException(400, "A valid file path is required.")

    if not isinstance(content, str):
        raise HTTPException(400, "File content must be text.")

    if len(content.encode("utf-8")) > MAX_FILE_READ_SIZE:
        raise HTTPException(413, "File exceeds the 1 MB limit.")

    root, file_path = resolve_repository_path(repository, path)
    validate_file_operation_path(root, path)

    if is_sensitive_file(file_path):
        raise HTTPException(403, "Creating sensitive files is forbidden.")

    if not file_path.parent.exists() or not file_path.parent.is_dir():
        raise HTTPException(404, "Parent directory not found.")

    if file_path.exists() or file_path.is_symlink():
        raise HTTPException(409, "File already exists.")

    try:
        file_path.write_text(content, encoding="utf-8")
    except OSError:
        raise HTTPException(500, "Could not create the file.")

    return {
        "repository_id": repository_id,
        "path": file_path.relative_to(root).as_posix(),
        "message": "File created successfully."
    }


@app.patch("/repositories/{repository_id}/files")
def rename_repository_file(repository_id: str, request: dict):
    repository = require_repository(repository_id)

    path = request.get("path")
    new_name = request.get("new_name")

    if not isinstance(path, str) or not path.strip():
        raise HTTPException(400, "A valid source path is required.")

    if (
        not isinstance(new_name, str)
        or not new_name.strip()
        or new_name in {".", ".."}
        or "/" in new_name
        or "\\" in new_name
    ):
        raise HTTPException(400, "A valid new filename is required.")

    root, source_path = resolve_repository_path(repository, path)
    validate_file_operation_path(root, path)

    if not source_path.exists() or not source_path.is_file():
        raise HTTPException(404, "Source file not found.")

    if source_path.is_symlink() or is_sensitive_file(source_path):
        raise HTTPException(403, "Renaming this file is forbidden.")

    destination = source_path.parent / new_name
    destination_relative = destination.relative_to(root).as_posix()

    resolve_repository_path(repository, destination_relative)
    validate_file_operation_path(root, destination_relative)

    if is_sensitive_file(destination):
        raise HTTPException(403, "Renaming to a sensitive filename is forbidden.")

    if destination.exists() or destination.is_symlink():
        raise HTTPException(409, "A file with that name already exists.")

    try:
        source_path.rename(destination)
    except OSError:
        raise HTTPException(500, "Could not rename the file.")

    return {
        "repository_id": repository_id,
        "old_path": source_path.relative_to(root).as_posix(),
        "new_path": destination.relative_to(root).as_posix(),
        "message": "File renamed successfully."
    }


@app.delete("/repositories/{repository_id}/files")
def delete_repository_file(repository_id: str, request: dict):
    repository = require_repository(repository_id)

    path = request.get("path")

    if not isinstance(path, str) or not path.strip():
        raise HTTPException(400, "A valid file path is required.")

    root, file_path = resolve_repository_path(repository, path)
    validate_file_operation_path(root, path)

    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(404, "File not found.")

    if file_path.is_symlink() or is_sensitive_file(file_path):
        raise HTTPException(403, "Deleting this file is forbidden.")

    try:
        file_path.unlink()
    except OSError:
        raise HTTPException(500, "Could not delete the file.")

    return {
        "repository_id": repository_id,
        "path": path,
        "message": "File deleted successfully."
    }


@app.get("/repositories/{repository_id}/changes")
def repository_file_changes(repository_id: str):
    repository = require_repository(repository_id)

    try:
        return get_file_changes(
            repository_id,
            repository["repository_path"]
        )
    except ValueError as error:
        raise HTTPException(400, str(error))


@app.get("/")
def home():
    return {
        "message": "AI Codebase Engineer API is running.",
        "version": "0.2.0"
    }


@app.get("/repositories")
def repositories():
    return {"repositories": list_repositories()}




MAX_UPLOAD_SIZE = 50 * 1024 * 1024  # 50 MB
UPLOAD_CHUNK_SIZE = 1024 * 1024     # 1 MB


@app.post("/repositories/import-github")
def import_github_repository(request: GitHubRepositoryImport):
    repository_url = request.repository_url.strip()
    parsed = urlparse(repository_url)

    if parsed.scheme != "https" or parsed.hostname != "github.com":
        raise HTTPException(
            400,
            "Only HTTPS GitHub repository URLs are supported."
        )

    parts = [part for part in parsed.path.strip("/").split("/") if part]

    if len(parts) != 2:
        raise HTTPException(
            400,
            "Use a repository URL like https://github.com/owner/repository"
        )

    owner, repo = parts
    repo = repo.removesuffix(".git")

    if not re.fullmatch(r"[A-Za-z0-9_.-]+", owner) or not re.fullmatch(
        r"[A-Za-z0-9_.-]+", repo
    ):
        raise HTTPException(400, "Invalid GitHub owner or repository name.")

    repository_id = str(uuid.uuid4())
    zip_path = REPOSITORIES_DIR / f"{repository_id}.zip"
    repository_path = REPOSITORIES_DIR / repository_id

    try:
        api_url = f"https://api.github.com/repos/{owner}/{repo}"

        metadata_response = requests.get(
            api_url,
            headers={"Accept": "application/vnd.github+json"},
            timeout=20
        )

        if metadata_response.status_code == 404:
            raise HTTPException(
                404,
                "GitHub repository not found or not publicly accessible."
            )

        metadata_response.raise_for_status()
        metadata = metadata_response.json()
        default_branch = metadata.get("default_branch")

        if not default_branch:
            raise HTTPException(
                400,
                "Could not determine the repository's default branch."
            )

        archive_url = (
            f"https://api.github.com/repos/{owner}/{repo}"
            f"/zipball/{default_branch}"
        )

        with requests.get(
            archive_url,
            headers={"Accept": "application/vnd.github+json"},
            stream=True,
            timeout=(20, 60)
        ) as response:

            response.raise_for_status()

            final_host = urlparse(response.url).hostname
            if final_host not in {"api.github.com", "codeload.github.com"}:
                raise HTTPException(
                    400,
                    "GitHub returned an unexpected archive location."
                )

            total_size = 0

            with zip_path.open("wb") as archive_file:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue

                    total_size += len(chunk)

                    if total_size > 50 * 1024 * 1024:
                        raise HTTPException(
                            413,
                            "GitHub repository archive exceeds the 50 MB limit."
                        )

                    archive_file.write(chunk)

        if total_size == 0:
            raise HTTPException(400, "GitHub returned an empty archive.")

        extraction = extract_repository(
            str(zip_path),
            str(repository_path)
        )

        if extraction["file_count"] == 0:
            raise HTTPException(
                400,
                "The GitHub repository archive contains no usable files."
            )

        create_baseline(repository_id, str(repository_path))
        create_baseline(repository_id, str(repository_path))
        register_repository(repository_id, repository_path)

        return {
            "repository_id": repository_id,
            "file_count": extraction["file_count"],
            "repository_name": metadata.get("full_name"),
            "default_branch": default_branch,
            "message": (
                "GitHub repository imported successfully. "
                "Index it before querying."
            )
        }

    except HTTPException:
        shutil.rmtree(repository_path, ignore_errors=True)
        raise

    except ValueError as error:
        shutil.rmtree(repository_path, ignore_errors=True)
        raise HTTPException(400, str(error))

    except requests.exceptions.RequestException as error:
        shutil.rmtree(repository_path, ignore_errors=True)
        logger.exception("GitHub download failed: %s", repository_url)
        raise HTTPException(
            502,
            "Could not download the public GitHub repository."
        ) from error

    except Exception as error:
        shutil.rmtree(repository_path, ignore_errors=True)
        logger.exception("GitHub import failed: %s", repository_url)
        raise HTTPException(
            500,
            "GitHub repository import failed. Please try again."
        ) from error

    finally:
        zip_path.unlink(missing_ok=True)


@app.post("/repositories/upload")
async def upload_repository(file: UploadFile = File(...)):
    filename = file.filename or ""

    if not filename.lower().endswith(".zip"):
        raise HTTPException(400, "Please upload a ZIP file.")

    repository_id = str(uuid.uuid4())
    zip_path = REPOSITORIES_DIR / f"{repository_id}.zip"
    repository_path = REPOSITORIES_DIR / repository_id

    try:
        total_size = 0

        with zip_path.open("wb") as buffer:
            while True:
                chunk = await file.read(UPLOAD_CHUNK_SIZE)

                if not chunk:
                    break

                total_size += len(chunk)

                if total_size > MAX_UPLOAD_SIZE:
                    raise HTTPException(
                        413,
                        "ZIP upload exceeds the 50 MB limit."
                    )

                buffer.write(chunk)

        if total_size == 0:
            raise HTTPException(400, "The uploaded ZIP file is empty.")

        extraction = extract_repository(
            str(zip_path),
            str(repository_path)
        )

        if extraction["file_count"] == 0:
            raise HTTPException(
                400,
                "ZIP archive contains no files."
            )

        register_repository(repository_id, repository_path)

        return {
            "repository_id": repository_id,
            "file_count": extraction["file_count"],
            "message": (
                "Repository uploaded successfully. "
                "Index it before querying."
            )
        }

    except HTTPException:
        shutil.rmtree(repository_path, ignore_errors=True)
        raise

    except (ValueError, zipfile.BadZipFile) as error:
        shutil.rmtree(repository_path, ignore_errors=True)
        raise HTTPException(400, str(error))

    except Exception as error:
        logger.exception("Repository upload failed: %s", repository_id)
        shutil.rmtree(repository_path, ignore_errors=True)
        raise HTTPException(
            500,
            "Repository upload failed. Please try again."
        ) from error

    finally:
        zip_path.unlink(missing_ok=True)
        await file.close()

def safely_mark_repository_unindexed(repository_id):
    try:
        mark_repository_unindexed(repository_id)
    except Exception:
        logger.exception(
            "Could not mark repository as unindexed: %s",
            repository_id
        )


@app.post("/repositories/{repository_id}/index")
def index_repository_endpoint(repository_id: str):
    repository = require_repository(repository_id)

    try:
        stats = index_repository(
            repository_id=repository_id,
            repository_path=repository["repository_path"],
            embedding_model=get_embedding_model()
        )

        mark_repository_indexed(repository_id, stats)

        return {
            **stats,
            "message": "Repository indexed successfully."
        }

    except ValueError as error:
        safely_mark_repository_unindexed(repository_id)
        raise HTTPException(400, str(error))

    except Exception:
        safely_mark_repository_unindexed(repository_id)
        logger.exception(
            "Repository indexing failed: %s",
            repository_id
        )
        raise HTTPException(
            500,
            "Repository indexing failed. Please try again."
        )


@app.post("/repositories/{repository_id}/ask")
def ask_repository(
    repository_id: str,
    request: RepositoryQuestion
):
    require_indexed_repository(repository_id)

    try:
        result = answer_repository_question(
            repository_id=repository_id,
            question=request.question,
            llm=get_llm(),
            embedding_model=get_embedding_model(),
            top_k=request.top_k
        )
        return result

    except RuntimeError as error:
        raise HTTPException(503, str(error))

    except Exception:
        logger.exception(
            "Question answering failed for repository: %s",
            repository_id
        )
        raise HTTPException(
            500,
            "Question answering failed. Please try again."
        )


@app.get("/repositories/{repository_id}/symbols")
def search_repository_symbols(repository_id: str, query: str):
    require_indexed_repository(repository_id)

    if not query.strip():
        raise HTTPException(400, "Query cannot be empty.")

    return {
        "query": query,
        "results": find_symbol(repository_id, query)
    }


@app.get("/repositories/{repository_id}/symbols/{symbol_name}")
def get_repository_symbol(repository_id: str, symbol_name: str):
    require_indexed_repository(repository_id)

    return {
        "symbol": symbol_name,
        "results": find_symbol_exact(repository_id, symbol_name)
    }


@app.get("/repositories/{repository_id}/callers")
def get_symbol_callers(repository_id: str, symbol_name: str):
    require_indexed_repository(repository_id)

    return {
        "symbol": symbol_name,
        "direct_callers": find_direct_callers(repository_id, symbol_name)
    }


@app.get("/repositories/{repository_id}/callers/all")
def get_all_symbol_callers(repository_id: str, symbol_name: str):
    require_indexed_repository(repository_id)

    return {
        "symbol": symbol_name,
        "callers": find_all_callers(repository_id, symbol_name)
    }


@app.get("/repositories/{repository_id}/trace")
def trace_repository_calls(repository_id: str, function_name: str):
    require_indexed_repository(repository_id)

    return {
        "function": function_name,
        "calls": trace_calls(repository_id, function_name)
    }


@app.get("/repositories/{repository_id}/impact")
def get_symbol_impact(repository_id: str, symbol_name: str):
    require_indexed_repository(repository_id)

    return {
        "symbol": symbol_name,
        "callers": analyze_impact(repository_id, symbol_name),
        "report": format_impact_report(repository_id, symbol_name)
    }


# ---------------------------------------------------------
# AI Coding Agent
# ---------------------------------------------------------

@app.post("/repositories/{repository_id}/code/plan")
def create_code_plan(
    repository_id: str,
    request: CodeChangeRequest
):
    require_indexed_repository(repository_id)

    try:
        return plan_code_changes(
            repository_id=repository_id,
            request=request.request,
            llm=get_llm(),
            embedding_model=get_embedding_model(),
            top_k=request.top_k
        )

    except RuntimeError as error:
        raise HTTPException(503, str(error))

    except ValueError as error:
        raise HTTPException(400, str(error))

    except Exception:
        logger.exception("Code planning failed.")
        raise HTTPException(500, "Code planning failed.")









@app.post("/repositories/{repository_id}/code/propose")
def create_code_proposal(
    repository_id: str,
    request: CodeProposalRequest
):
    require_repository(repository_id)

    try:
        purge_expired_code_proposals()

        result = generate_ai_proposals(
            repository_id=repository_id,
            request=request.request,
            plan=request.plan,
            llm=get_llm()
        )

        proposals = result.get("proposals", [])

        if result.get("status") != "proposal_ready" or not proposals:
            return result

        proposal_id = str(uuid.uuid4())

        _PENDING_CODE_PROPOSALS[proposal_id] = {
            "repository_id": repository_id,
            "proposals": proposals,
            "created_at": time.time()
        }

        return {
            **result,
            "proposal_id": proposal_id
        }

    except ValueError as error:
        raise HTTPException(400, str(error))

    except RuntimeError as error:
        raise HTTPException(503, str(error))

    except Exception:
        logger.exception("Code proposal generation failed.")
        raise HTTPException(500, "Code proposal generation failed.")





@app.post("/repositories/{repository_id}/code/apply")
def apply_code_proposal(
    repository_id: str,
    request: CodeApplyRequest
):
    require_repository(repository_id)
    purge_expired_code_proposals()

    pending = _PENDING_CODE_PROPOSALS.get(request.proposal_id)

    if pending is None:
        raise HTTPException(
            404,
            "Proposal not found or expired. Generate a new proposal."
        )

    if pending["repository_id"] != repository_id:
        raise HTTPException(404, "Proposal does not belong to this repository.")

    if not request.approved:
        _PENDING_CODE_PROPOSALS.pop(request.proposal_id, None)
        return {
            "status": "rejected",
            "files_modified": False
        }

    # Consume the proposal before applying to prevent replay.
    _PENDING_CODE_PROPOSALS.pop(request.proposal_id, None)

    try:
        result = apply_ai_proposals(
            repository_id=repository_id,
            proposals=pending["proposals"],
            approved=True
        )

        if result.get("status") == "applied":
            mark_repository_unindexed(repository_id)
            result["reindex_required"] = True

        return result

    except RuntimeError as error:
        raise HTTPException(409, str(error))

    except ValueError as error:
        raise HTTPException(400, str(error))

    except Exception:
        logger.exception("Applying code proposal failed.")
        raise HTTPException(500, "Could not apply code proposal.")




# =========================================================
# AI CODE CHANGE HISTORY
# =========================================================

@app.get("/repositories/{repository_id}/code/history")
def list_code_history(repository_id: str, limit: int = 50):
    require_repository(repository_id)

    try:
        return {
            "history": get_change_history(repository_id, limit)
        }
    except ValueError as error:
        raise HTTPException(400, str(error))


@app.get("/repositories/{repository_id}/code/history/{change_id}")
def read_code_history(repository_id: str, change_id: str):
    require_repository(repository_id)

    try:
        return get_change_details(repository_id, change_id)
    except ValueError as error:
        raise HTTPException(404, str(error))


@app.post("/repositories/{repository_id}/code/history/undo")
def undo_code_history(repository_id: str):
    require_repository(repository_id)

    try:
        result = undo_last_change(repository_id)

        if result.get("status") == "undone":
            mark_repository_unindexed(repository_id)
            result["reindex_required"] = True

        return result

    except RuntimeError as error:
        raise HTTPException(409, str(error))
    except ValueError as error:
        raise HTTPException(400, str(error))
    except Exception:
        logger.exception("Undo operation failed.")
        raise HTTPException(500, "Could not undo change.")


@app.post("/repositories/{repository_id}/code/history/{change_id}/revert-file")
def revert_code_history_file(
    repository_id: str,
    change_id: str,
    path: str
):
    require_repository(repository_id)

    try:
        result = revert_change_file(repository_id, change_id, path)

        if result.get("status") == "reverted":
            mark_repository_unindexed(repository_id)
            result["reindex_required"] = True

        return result

    except RuntimeError as error:
        raise HTTPException(409, str(error))
    except ValueError as error:
        raise HTTPException(400, str(error))
    except Exception:
        logger.exception("File revert failed.")
        raise HTTPException(500, "Could not revert file.")


# ---------------------------------------------------------
# Repository Execution (Phase 7)
# ---------------------------------------------------------

@app.post("/repositories/{repository_id}/execution/run")
def execute_repository_task(
    repository_id: str,
    request: RepositoryExecutionRequest
):
    repository = require_repository(repository_id)

    try:
        return run_repository_task(
            repository_path=repository["repository_path"],
            action=request.action,
            target=request.target,
            timeout=request.timeout
        )
    except ValueError as error:
        raise HTTPException(400, str(error))
    except Exception:
        logger.exception("Repository execution failed.")
        raise HTTPException(500, "Repository execution failed.")

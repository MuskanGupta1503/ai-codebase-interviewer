import logging
import shutil
import zipfile
import uuid
import requests
import re
from urllib.parse import urlparse
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, HTTPException

from backend.config import REPOSITORIES_DIR
from backend.models.api_models import (
    RepositoryQuestion,
    GitHubRepositoryImport
)
from backend.services.repository_service import extract_repository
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


logger = logging.getLogger(__name__)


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

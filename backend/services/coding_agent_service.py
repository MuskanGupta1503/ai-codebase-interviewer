import json

from backend.services.hybrid_search import hybrid_search
from backend.services.qa_service import (
    expand_related_symbols,
    resolve_symbol,
    load_symbol,
)
from backend.services.editing_intelligence import analyze_edit_impact
from backend.services.reference_analyzer import analyze_symbol_references
from backend.services.reference_resolution import classify_symbol_references
from backend.services.repository_metadata import extract_repository_metadata
from backend.services.repository_registry import get_repository


def build_repository_context(
    repository_id: str,
    request: str,
    embedding_model,
    top_k: int = 8
) -> dict:
    """
    Retrieve relevant repository code and expand related symbols.
    This function does not modify repository files.
    """

    chunks = hybrid_search(
        repository_id=repository_id,
        question=request,
        embedding_model=embedding_model,
        top_k=top_k
    )

    if not chunks:
        return {
            "sources": [],
            "context": "",
            "sufficient_evidence": False
        }

    expanded_chunks = expand_related_symbols(
        repository_id,
        chunks,
        max_depth=3,
        max_expanded=8
    )

    sources = []
    context_parts = []
    seen = set()

    for chunk in expanded_chunks:
        key = (
            chunk.get("file"),
            chunk.get("start_line"),
            chunk.get("end_line"),
            chunk.get("name")
        )

        if key in seen:
            continue

        seen.add(key)

        source = {
            "file": chunk["file"],
            "name": chunk.get("name"),
            "type": chunk.get("type"),
            "start_line": chunk.get("start_line"),
            "end_line": chunk.get("end_line"),
            "retrieval_method": chunk.get(
                "retrieval_method",
                "hybrid_search"
            )
        }

        sources.append(source)

        context_parts.append(
            f"""
File: {source['file']}
Symbol: {source['name']}
Type: {source['type']}
Lines: {source['start_line']}-{source['end_line']}

Code:
{chunk.get('content', '')}
"""
        )

    return {
        "sources": sources,
        "context": "\\n".join(context_parts),
        "sufficient_evidence": bool(context_parts)
    }



def build_dependent_caller_context(
    repository_id: str,
    impact_analysis: dict,
    max_symbols: int = 20,
    max_chars: int = 24000
) -> dict:
    """
    Load source code for confirmed callers identified by impact analysis.
    Ambiguous and unresolved relationships are intentionally excluded.
    """

    sources = []
    context_parts = []
    seen = set()
    total_chars = 0

    for relationship in impact_analysis.get("confirmed_relationships", []):
        caller_name = relationship.get("caller")
        caller_file = relationship.get("caller_file")

        if not caller_name or not caller_file:
            continue

        identity = (caller_file, caller_name)
        if identity in seen:
            continue

        seen.add(identity)

        if len(sources) >= max_symbols or total_chars >= max_chars:
            break

        symbol = resolve_symbol(
            repository_id,
            caller_name,
            preferred_file=caller_file
        )

        if not symbol:
            continue

        chunk = load_symbol(repository_id, symbol)
        if not chunk:
            continue

        content = chunk.get("content", "")
        if not content:
            continue

        remaining = max_chars - total_chars
        if len(content) > remaining:
            content = content[:remaining]
            if not content:
                break

        source = {
            "file": chunk["file"],
            "name": chunk["name"],
            "type": chunk.get("type"),
            "start_line": chunk["start_line"],
            "end_line": chunk["end_line"],
        }

        sources.append(source)
        context_parts.append(
            f"""
File: {source['file']}
Symbol: {source['name']}
Type: {source['type']}
Lines: {source['start_line']}-{source['end_line']}

Code:
{content}
"""
        )

        total_chars += len(content)

    return {
        "sources": sources,
        "context": "\n".join(context_parts),
        "loaded_count": len(sources),
        "truncated": (
            len(sources) >= max_symbols or total_chars >= max_chars
        )
    }


def plan_code_changes(
    repository_id: str,
    request: str,
    llm,
    embedding_model,
    top_k: int = 8
) -> dict:
    """
    Analyze a developer request and generate a grounded implementation plan.

    Planning is read-only. No repository files are modified.
    """

    request = request.strip()

    if not request:
        raise ValueError("Coding request cannot be empty.")

    repository_context = build_repository_context(
        repository_id=repository_id,
        request=request,
        embedding_model=embedding_model,
        top_k=top_k
    )

    if not repository_context["sufficient_evidence"]:
        return {
            "status": "insufficient_context",
            "request": request,
            "plan": None,
            "sources": [],
            "message": "Could not find enough relevant repository code."
        }

    # Identify callers and potentially affected files before planning.
    target_symbols = [
        {"name": item["name"], "file": item["file"]}
        for item in repository_context["sources"]
        if item.get("name") and item.get("file")
    ]

    target_files = sorted({
        item["file"]
        for item in repository_context["sources"]
        if item.get("file")
    })

    impact_analysis = analyze_edit_impact(
        repository_id=repository_id,
        target_symbols=target_symbols,
        target_files=target_files if not target_symbols else None,
        max_depth=3,
        max_results=50
    )

    dependent_context = build_dependent_caller_context(
        repository_id=repository_id,
        impact_analysis=impact_analysis,
        max_symbols=20,
        max_chars=24000
    )

    # Analyze imports, aliases and qualified references to target symbols.
    reference_analysis = {
        "status": "skipped_no_target_symbols",
        "references": [],
        "classification_counts": {
            "confirmed": 0,
            "ambiguous": 0,
            "unresolved": 0
        }
    }

    if target_symbols:
        repository = get_repository(repository_id)

        if repository:
            repository_path = repository["repository_path"]

            raw_references = analyze_symbol_references(
                repository_path=repository_path,
                target_symbols=target_symbols
            )

            try:
                repository_metadata = extract_repository_metadata(
                    repository_path
                )
            except (OSError, UnicodeDecodeError, SyntaxError):
                # Without complete metadata, references remain conservative.
                repository_metadata = {}

            reference_analysis = classify_symbol_references(
                repository_path=repository_path,
                target_symbols=target_symbols,
                analysis_result=raw_references,
                repository_metadata=repository_metadata
            )
        else:
            reference_analysis["status"] = "repository_not_found"

    messages = [
        {
            "role": "system",
            "content": """
You are an expert software engineer planning changes to an existing repository.

Analyze the developer request using ONLY the supplied repository evidence.

Return a valid JSON object with this structure:
{
  "summary": "Brief description",
  "understanding": "What needs to change",
  "steps": [
    {
      "description": "Implementation step",
      "files": ["existing/path.py"],
      "reason": "Why this change is needed"
    }
  ],
  "files_to_modify": ["existing/path.py"],
  "files_to_create": [],
  "risks": [],
  "assumptions": [],
  "missing_information": []
}

Rules:
1. Do not invent existing files, functions, classes or APIs.
2. Only list existing files that appear in the supplied evidence.
3. If a new file is needed, list it under files_to_create.
4. Do not generate code yet.
5. Explain dependencies between implementation steps.
6. Identify risks and missing information honestly.
7. If evidence is insufficient, say so in missing_information.
8. Return JSON only. No Markdown fences.
"""
        },
        {
            "role": "user",
            "content": f"""
Developer request:
{request}

Repository evidence:
{repository_context['context']}

Source metadata:
{json.dumps(repository_context['sources'], indent=2)}

Call-graph impact analysis:
{json.dumps(impact_analysis, indent=2)}

Import and symbol reference analysis:
{json.dumps(reference_analysis, indent=2)}

Confirmed dependent caller source code:
{dependent_context['context']}

Dependent caller source metadata:
{json.dumps(dependent_context['sources'], indent=2)}

Planning guidance:
- Consider confirmed callers and affected files when planning the change.
- Include dependent files in files_to_modify only when the request requires their modification.
- Treat ambiguous relationships and unresolved callers as uncertain evidence.
- Use confirmed import references as evidence of dependencies.
- Treat ambiguous references as candidates, not proven dependencies.
- Do not count multiple AST observations of the same usage as separate dependencies.
- Do not modify dependent files unless the requested change requires it.
- Do not claim that a file's contents were inspected unless they appear in repository evidence.

Create an implementation plan.
"""
        }
    ]

    response = llm.generate(messages)

    try:
        plan = json.loads(response)
    except (json.JSONDecodeError, TypeError):
        return {
            "status": "invalid_model_response",
            "request": request,
            "plan": None,
            "sources": repository_context["sources"],
            "impact_analysis": impact_analysis,
            "reference_analysis": reference_analysis,
            "dependent_sources": dependent_context["sources"],
            "raw_response": response
        }

    return {
        "status": "plan_ready",
        "request": request,
        "plan": plan,
        "sources": repository_context["sources"],
        "impact_analysis": impact_analysis,
        "reference_analysis": reference_analysis,
        "dependent_sources": dependent_context["sources"]
    }


# =========================================================
# CODE GENERATION — PROPOSALS ONLY
# =========================================================

def generate_code_changes(
    repository_id: str,
    request: str,
    plan: dict,
    llm
) -> dict:
    """
    Generate proposed file contents and unified diffs.

    This function is read-only. It never modifies repository files.
    """

    import difflib
    from pathlib import Path

    from backend.services.repository_registry import get_repository

    repository = get_repository(repository_id)

    if not repository:
        raise ValueError("Repository not found.")

    repository_root = Path(
        repository["repository_path"]
    ).resolve()

    files_to_modify = plan.get("files_to_modify", [])

    if not files_to_modify:
        return {
            "status": "no_files_to_modify",
            "proposals": []
        }

    if len(files_to_modify) > 10:
        raise ValueError("A single proposal cannot modify more than 10 files.")

    proposals = []

    for relative_path in files_to_modify:

        candidate = Path(relative_path)

        if candidate.is_absolute() or ".." in candidate.parts:
            raise ValueError("Unsafe file path in implementation plan.")

        target = (repository_root / candidate).resolve()

        if not target.is_relative_to(repository_root):
            raise ValueError("File path escapes the repository.")

        if target.is_symlink() or not target.is_file():
            raise ValueError(
                f"Planned file does not exist or is unsafe: {relative_path}"
            )

        if any(part in {
            ".git", ".venv", "venv", "__pycache__",
            "node_modules", ".idea", ".pytest_cache"
        } for part in candidate.parts):
            raise ValueError("Cannot modify an ignored directory.")

        if target.name.lower() in {
            ".env", "id_rsa", "id_ed25519",
            "credentials.json", "service-account.json"
        }:
            raise ValueError("Cannot modify a sensitive file.")

        if target.name.lower().startswith(".env.") and target.name.lower() != ".env.example":
            raise ValueError("Cannot modify a sensitive environment file.")

        if target.suffix.lower() in {".pem", ".key", ".p12", ".pfx"}:
            raise ValueError("Cannot modify a sensitive file.")

        if target.stat().st_size > 1024 * 1024:
            raise ValueError("File exceeds the 1 MB editing limit.")

        original_content = target.read_text(encoding="utf-8")

        messages = [
            {
                "role": "system",
                "content": """
You are an expert software engineer modifying an existing source file.

Generate the complete updated contents of the requested file.

Rules:
1. Preserve existing functionality unless the request requires a change.
2. Make only changes necessary for the developer request.
3. Follow the existing coding style.
4. Do not invent dependencies or APIs.
5. Do not omit unrelated existing code.
6. Do not return explanations or Markdown fences.
7. Return ONLY the complete updated file contents.
"""
            },
            {
                "role": "user",
                "content": f"""
Developer request:
{request}

Implementation plan:
{json.dumps(plan, indent=2)}

Target file:
{relative_path}

Current complete file contents:
<current_file>
{original_content}
</current_file>

Generate the complete updated contents of this file.
"""
            }
        ]

        proposed_content = llm.generate(messages)

        if not isinstance(proposed_content, str) or not proposed_content.strip():
            raise ValueError(
                f"Model returned empty content for {relative_path}."
            )

        diff = "".join(difflib.unified_diff(
            original_content.splitlines(keepends=True),
            proposed_content.splitlines(keepends=True),
            fromfile=f"a/{relative_path}",
            tofile=f"b/{relative_path}"
        ))

        proposals.append({
            "path": relative_path,
            "original_content": original_content,
            "proposed_content": proposed_content,
            "diff": diff,
            "changed": original_content != proposed_content
        })

    return {
        "status": "proposal_ready",
        "request": request,
        "proposals": proposals,
        "approval_required": True,
        "files_modified": False
    }



def apply_code_changes(repository_id, proposals, approved=False):
    """Safely apply a complete set of approved file modifications."""
    import os
    import shutil
    import tempfile
    from pathlib import Path
    from backend.services.repository_registry import get_repository

    if not approved:
        return {
            "status": "approval_required",
            "files_modified": False,
            "message": "Explicit approval is required."
        }

    if not isinstance(proposals, list):
        raise ValueError("Proposals must be a list.")

    if len(proposals) > 10:
        raise ValueError("A proposal cannot modify more than 10 files.")

    repository = get_repository(repository_id)
    if not repository:
        raise ValueError("Repository not found.")

    root = Path(repository["repository_path"]).resolve()
    ignored = {
        ".git", ".venv", "venv", "__pycache__",
        "node_modules", ".idea", ".pytest_cache"
    }
    sensitive_names = {
        ".env", "id_rsa", "id_ed25519",
        "credentials.json", "service-account.json"
    }
    sensitive_extensions = {".pem", ".key", ".p12", ".pfx"}

    staged = []
    seen = set()

    # Validate the entire change set before writing anything.
    for item in proposals:
        if not isinstance(item, dict):
            raise ValueError("Invalid proposal item.")

        relative_text = item.get("path")
        if not isinstance(relative_text, str) or not relative_text.strip():
            raise ValueError("Every proposal must have a valid path.")

        relative = Path(relative_text)

        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Unsafe path: {relative_text}")

        normalized = relative.as_posix()
        if normalized in seen:
            raise ValueError(f"Duplicate proposal path: {normalized}")
        seen.add(normalized)

        if any(part.lower() in ignored for part in relative.parts):
            raise ValueError(f"Ignored directory: {normalized}")

        target = root / relative

        current = root
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                raise ValueError(f"Symlink paths are not allowed: {normalized}")

        target = target.resolve()

        if not target.is_relative_to(root):
            raise ValueError(f"Path escapes repository: {normalized}")

        if not target.is_file():
            raise ValueError(f"Existing file required: {normalized}")

        name = target.name.lower()
        if (
            name in sensitive_names
            or (name.startswith(".env.") and name != ".env.example")
            or target.suffix.lower() in sensitive_extensions
        ):
            raise ValueError(f"Sensitive file cannot be modified: {normalized}")

        if target.stat().st_size > 1_000_000:
            raise ValueError(f"File exceeds 1 MB: {normalized}")

        original = target.read_text(encoding="utf-8")
        if original != item.get("original_content"):
            raise RuntimeError(
                f"File changed since proposal generation: {normalized}"
            )

        proposed = item.get("proposed_content")
        if not isinstance(proposed, str) or not proposed.strip():
            raise ValueError(f"Empty proposal: {normalized}")

        if original == proposed:
            continue

        if target.suffix.lower() == ".py":
            compile(proposed, str(target), "exec")

        staged.append((target, original, proposed))

    if not staged:
        return {"status": "nothing_to_apply", "files_modified": False}

    temporary_files = []
    backups = []
    applied = []

    try:
        # Prepare every proposed file and backup before replacing anything.
        for target, original, proposed in staged:
            fd, temp_name = tempfile.mkstemp(
                prefix=".ai-proposal-", dir=str(target.parent)
            )
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(proposed)
                handle.flush()
                os.fsync(handle.fileno())

            temp_path = Path(temp_name)
            os.chmod(temp_path, target.stat().st_mode)
            temporary_files.append((target, temp_path))

            fd, backup_name = tempfile.mkstemp(
                prefix=".ai-backup-", dir=str(target.parent)
            )
            os.close(fd)
            backup_path = Path(backup_name)
            shutil.copy2(target, backup_path)
            backups.append((target, backup_path))

        # Replace files only after all staging succeeds.
        for target, temp_path in temporary_files:
            os.replace(temp_path, target)
            applied.append(target)

    except Exception:
        # Restore already-replaced files from their same-directory backups.
        for target in reversed(applied):
            backup = next(path for saved_target, path in backups
                          if saved_target == target)
            os.replace(backup, target)
        raise

    finally:
        for _, temp_path in temporary_files:
            if temp_path.exists():
                temp_path.unlink()

        for _, backup_path in backups:
            if backup_path.exists():
                backup_path.unlink()

    return {
        "status": "applied",
        "files_modified": True,
        "modified_files": [
            str(target.relative_to(root)) for target, _, _ in staged
        ]
    }

import difflib
import json
import os
import tempfile
from pathlib import Path

from backend.services.repository_registry import get_repository
from backend.services.change_history_service import record_change


IGNORED_DIRS = {
    ".git", ".venv", "venv", "__pycache__",
    "node_modules", ".idea", ".pytest_cache"
}

SENSITIVE_NAMES = {
    ".env", "id_rsa", "id_ed25519",
    "credentials.json", "service-account.json"
}

SENSITIVE_EXTENSIONS = {".pem", ".key", ".p12", ".pfx"}


def safe_target(root, relative_path):
    candidate = Path(relative_path)

    if not relative_path or candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("Unsafe repository path.")

    if any(part in IGNORED_DIRS for part in candidate.parts):
        raise ValueError("Cannot modify an ignored directory.")

    target = root / candidate
    current = root

    for part in candidate.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Symlink paths are not allowed.")

    target = target.resolve()

    if not target.is_relative_to(root):
        raise ValueError("Path escapes repository.")

    name = target.name.lower()

    if name in SENSITIVE_NAMES:
        raise ValueError("Cannot modify a sensitive file.")

    if name.startswith(".env.") and name != ".env.example":
        raise ValueError("Cannot modify a sensitive environment file.")

    if target.suffix.lower() in SENSITIVE_EXTENSIONS:
        raise ValueError("Cannot modify a sensitive file.")

    return target



def _parse_targeted_edits(response):
    """Parse the model's JSON edit instructions."""
    import re

    if not isinstance(response, str) or not response.strip():
        raise ValueError("The model returned an empty response.")

    cleaned = response.strip()

    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError:
        first = cleaned.find("{")
        last = cleaned.rfind("}")
        if first < 0 or last <= first:
            raise ValueError("The model did not return valid JSON.")
        payload = json.loads(cleaned[first:last + 1])

    edits = payload.get("edits") if isinstance(payload, dict) else None

    if not isinstance(edits, list) or not edits:
        raise ValueError("Response must contain a non-empty edits array.")

    if len(edits) > 20:
        raise ValueError("A maximum of 20 targeted edits is allowed.")

    for edit in edits:
        if not isinstance(edit, dict):
            raise ValueError("Each edit must be a JSON object.")

        find_text = edit.get("find")
        replace_text = edit.get("replace")

        if not isinstance(find_text, str) or not find_text:
            raise ValueError("Every edit needs a non-empty find string.")

        if not isinstance(replace_text, str):
            raise ValueError("Every edit needs a string replace value.")

    return edits


def _apply_targeted_edits(original, edits):
    """Apply exact, unique text replacements without guessing."""
    updated = original

    for index, edit in enumerate(edits, start=1):
        find_text = edit["find"]
        replace_text = edit["replace"]

        matches = updated.count(find_text)

        if matches != 1:
            raise ValueError(
                f"Edit {index}: expected exactly one match, found {matches}. "
                "Provide a more specific find string."
            )

        updated = updated.replace(find_text, replace_text, 1)

    if updated == original:
        raise ValueError("The proposed edits do not change the file.")

    return updated


def generate_code_changes(repository_id, request, plan, llm):
    """
    Generate read-only code proposals.
    Existing files use exact targeted edits; new files use full contents.
    """

    repository = get_repository(repository_id)

    if not repository:
        raise ValueError("Repository not found.")

    root = Path(repository["repository_path"]).resolve()
    operations = []

    for action, key in [
        ("modify", "files_to_modify"),
        ("create", "files_to_create"),
        ("delete", "files_to_delete")
    ]:
        for item in plan.get(key, []):
            path = item.get("path") if isinstance(item, dict) else item

            if not isinstance(path, str):
                raise ValueError("Invalid file path in plan.")

            operations.append((action, path))

    if not operations:
        return {"status": "no_files_to_change", "proposals": []}

    if len(operations) > 10:
        raise ValueError("Maximum 10 file operations per proposal.")

    paths = [path for _, path in operations]

    if len(paths) != len(set(paths)):
        raise ValueError("Duplicate paths in implementation plan.")

    proposals = []

    for action, relative_path in operations:
        target = safe_target(root, relative_path)

        if action in ("modify", "delete"):
            if not target.is_file():
                raise ValueError(f"File does not exist: {relative_path}")

            if target.stat().st_size > 1_000_000:
                raise ValueError("File exceeds 1 MB limit.")

            original = target.read_text(encoding="utf-8")
        else:
            if target.exists():
                raise ValueError(f"File already exists: {relative_path}")

            if not target.parent.is_dir():
                raise ValueError("Parent directory must already exist.")

            original = None

        if action == "delete":
            proposed = None
            diff = "".join(difflib.unified_diff(
                original.splitlines(keepends=True),
                [],
                fromfile="a/" + relative_path,
                tofile="/dev/null"
            ))

        else:
            feedback = ""

            for attempt in range(1, 4):
                if action == "modify":
                    task = f"""
Developer request:
{request}

Implementation plan:
{json.dumps(plan, indent=2)}

Target file:
{relative_path}

Original file contents:
<current_file>
{original}
</current_file>

Return JSON only, using this exact structure:
{{
  "edits": [
    {{
      "find": "an exact, unique existing code snippet",
      "replace": "the complete replacement snippet"
    }}
  ]
}}

Rules:
1. Do not return the complete file.
2. Each find string must occur exactly once in the original file or in the
   file after earlier edits in this same response.
3. Include enough surrounding lines to make each find string unique.
4. Preserve unrelated code and formatting.
5. Use an empty replace string only when intentionally deleting code.
6. Do not invent unrelated changes.
7. If adding code, anchor it to a unique existing snippet and include that
   snippet in the replacement so it remains in the file.
"""
                else:
                    task = f"""
Developer request:
{request}

Implementation plan:
{json.dumps(plan, indent=2)}

Create a new file:
{relative_path}

Return only the complete file contents.
Do not use Markdown fences or explanations.
"""

                if feedback:
                    task += "\n\nPrevious attempt failed validation:\n" + feedback
                    task += "\nReturn a corrected response."

                messages = [
                    {
                        "role": "system",
                        "content": (
                            "You are an expert software engineer. "
                            "Follow the requested output format exactly. "
                            "Do not invent unrelated code."
                        )
                    },
                    {"role": "user", "content": task}
                ]

                try:
                    response = llm.generate(messages)

                    if action == "modify":
                        edits = _parse_targeted_edits(response)
                        proposed = _apply_targeted_edits(original, edits)
                    else:
                        if not isinstance(response, str) or not response.strip():
                            raise ValueError("The model returned empty file contents.")
                        proposed = response

                    if target.suffix.lower() == ".py":
                        compile(proposed, str(target), "exec")

                    break

                except (ValueError, SyntaxError, json.JSONDecodeError) as error:
                    feedback = str(error)

                    if attempt == 3:
                        raise ValueError(
                            f"Could not generate a valid proposal for "
                            f"{relative_path} after 3 attempts: {feedback}"
                        ) from error

            diff = "".join(difflib.unified_diff(
                (original or "").splitlines(keepends=True),
                proposed.splitlines(keepends=True),
                fromfile="a/" + relative_path if original is not None else "/dev/null",
                tofile="b/" + relative_path
            ))

        proposals.append({
            "action": action,
            "path": relative_path,
            "original_content": original,
            "proposed_content": proposed,
            "diff": diff,
            "changed": action != "modify" or original != proposed
        })

    return {
        "status": "proposal_ready",
        "request": request,
        "proposals": proposals,
        "approval_required": True,
        "files_modified": False
    }

def apply_code_changes(repository_id, proposals, approved=False):
    if not approved:
        return {
            "status": "approval_required",
            "files_modified": False
        }

    repository = get_repository(repository_id)

    if not repository:
        raise ValueError("Repository not found.")

    root = Path(repository["repository_path"]).resolve()
    validated = []
    seen = set()

    for item in proposals:
        action = item.get("action", "modify")
        relative = item.get("path")

        if action not in ("modify", "create", "delete"):
            raise ValueError("Unsupported operation.")

        if relative in seen:
            raise ValueError("Duplicate proposal path: " + str(relative))

        seen.add(relative)
        target = safe_target(root, relative)

        original = item.get("original_content")
        proposed = item.get("proposed_content")

        if action == "create":
            if target.exists() or original is not None:
                raise ValueError("Invalid create proposal: " + relative)

            if not isinstance(proposed, str) or not proposed.strip():
                raise ValueError("Empty create proposal: " + relative)

        else:
            if not target.is_file():
                raise ValueError("File does not exist: " + relative)

            if target.stat().st_size > 1_000_000:
                raise ValueError("File exceeds 1 MB limit.")

            current = target.read_text(encoding="utf-8")

            if current != original:
                raise RuntimeError("File changed since proposal: " + relative)

            if action == "modify":
                if not isinstance(proposed, str) or not proposed.strip():
                    raise ValueError("Empty modification: " + relative)

            elif proposed is not None:
                raise ValueError("Delete proposal must have no proposed content.")

        if action in ("modify", "create") and target.suffix.lower() == ".py":
            compile(proposed, str(target), "exec")

        validated.append((action, relative, target, original, proposed))

    if not validated:
        return {"status": "nothing_to_apply", "files_modified": False}

    staged = []
    applied = []

    try:
        # Stage all proposed contents and backups before changing targets.
        for action, relative, target, original, proposed in validated:
            backup = None
            temporary = None

            if action in ("modify", "delete"):
                fd, name = tempfile.mkstemp(dir=str(target.parent))
                with os.fdopen(fd, "wb") as handle:
                    handle.write(target.read_bytes())
                    handle.flush()
                    os.fsync(handle.fileno())
                backup = Path(name)

            if action in ("modify", "create"):
                fd, name = tempfile.mkstemp(dir=str(target.parent))
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(proposed)
                    handle.flush()
                    os.fsync(handle.fileno())
                temporary = Path(name)

            staged.append((action, relative, target, backup, temporary))

        # Apply changes.
        for action, relative, target, backup, temporary in staged:
            if action == "delete":
                target.unlink()
            else:
                os.replace(temporary, target)

            applied.append((action, target, backup))

        # Persist history before temporary backups are removed.
        history_files = [
            {
                "path": relative,
                "action": action,
                "before_content": original,
                "after_content": proposed,
            }
            for action, relative, target, original, proposed in validated
        ]

        change_id = record_change(repository_id, history_files)

    except Exception:
        for action, target, backup in reversed(applied):
            if action == "create":
                if target.exists():
                    target.unlink()
            elif backup and backup.exists():
                os.replace(backup, target)
        raise

    finally:
        for action, relative, target, backup, temporary in staged:
            if temporary and temporary.exists():
                temporary.unlink()

            if backup and backup.exists():
                backup.unlink()

    return {
        "status": "applied",
        "files_modified": True,
        "change_id": change_id,
        "modified_files": [
            path for action, path, *_ in validated if action == "modify"
        ],
        "created_files": [
            path for action, path, *_ in validated if action == "create"
        ],
        "deleted_files": [
            path for action, path, *_ in validated if action == "delete"
        ]
    }

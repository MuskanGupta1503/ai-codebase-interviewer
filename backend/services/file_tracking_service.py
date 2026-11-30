
import hashlib
import json
import os
from pathlib import Path

from backend.config import DATA_DIR


BASELINES_DIR = DATA_DIR / "file_baselines"

IGNORED_DIRECTORIES = {
    ".git", ".venv", "venv", "__pycache__",
    "node_modules", ".idea", ".pytest_cache"
}

SENSITIVE_FILENAMES = {
    ".env", "id_rsa", "id_ed25519",
    "credentials.json", "service-account.json"
}

SENSITIVE_EXTENSIONS = {
    ".pem", ".key", ".p12", ".pfx"
}


def is_trackable_file(path: Path) -> bool:
    name = path.name.lower()

    if name in SENSITIVE_FILENAMES:
        return False

    if name.startswith(".env.") and name != ".env.example":
        return False

    if path.suffix.lower() in SENSITIVE_EXTENSIONS:
        return False

    return True


def calculate_file_hash(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def scan_repository(repository_path: str) -> dict:
    root = Path(repository_path).resolve()
    result = {}

    for current_root, directories, filenames in os.walk(
        root,
        followlinks=False
    ):
        current = Path(current_root)

        directories[:] = [
            name for name in directories
            if name not in IGNORED_DIRECTORIES
            and not (current / name).is_symlink()
        ]

        for filename in filenames:
            file_path = current / filename

            if file_path.is_symlink() or not file_path.is_file():
                continue

            if not is_trackable_file(file_path):
                continue

            relative_path = file_path.relative_to(root).as_posix()

            result[relative_path] = calculate_file_hash(file_path)

    return result


def baseline_path(repository_id: str) -> Path:
    if (
        not repository_id
        or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in repository_id)
    ):
        raise ValueError("Invalid repository ID.")

    return BASELINES_DIR / f"{repository_id}.json"


def create_baseline(repository_id: str, repository_path: str) -> dict:
    BASELINES_DIR.mkdir(parents=True, exist_ok=True)

    files = scan_repository(repository_path)
    destination = baseline_path(repository_id)
    temporary = destination.with_suffix(".tmp")

    temporary.write_text(
        json.dumps(files, indent=2),
        encoding="utf-8"
    )
    temporary.replace(destination)

    return {
        "repository_id": repository_id,
        "file_count": len(files)
    }


def get_file_changes(repository_id: str, repository_path: str) -> dict:
    saved_baseline = baseline_path(repository_id)

    if not saved_baseline.exists():
        create_baseline(repository_id, repository_path)

        return {
            "repository_id": repository_id,
            "baseline_created": True,
            "added": [],
            "modified": [],
            "deleted": [],
            "total_changes": 0
        }

    baseline = json.loads(saved_baseline.read_text(encoding="utf-8"))
    current = scan_repository(repository_path)

    added = sorted(set(current) - set(baseline))
    deleted = sorted(set(baseline) - set(current))
    modified = sorted(
        path for path in set(current) & set(baseline)
        if current[path] != baseline[path]
    )

    return {
        "repository_id": repository_id,
        "baseline_created": False,
        "added": added,
        "modified": modified,
        "deleted": deleted,
        "total_changes": len(added) + len(modified) + len(deleted)
    }


import zipfile
from pathlib import Path, PurePosixPath

MAX_FILES = 5000
MAX_UNCOMPRESSED_SIZE = 100 * 1024 * 1024

IGNORED_DIRS = {
    ".git", ".venv", "venv", "__pycache__",
    "node_modules", ".idea", ".pytest_cache"
}


def extract_repository(zip_path: str, destination: str) -> dict:
    """Safely extract a repository ZIP and return its file structure."""

    destination_path = Path(destination).resolve()
    destination_path.mkdir(parents=True, exist_ok=True)

    extracted_files = []
    total_size = 0

    with zipfile.ZipFile(zip_path, "r") as archive:
        members = archive.infolist()

        if len(members) > MAX_FILES:
            raise ValueError("Repository contains too many files.")

        for member in members:
            if member.is_dir():
                continue

            member_path = PurePosixPath(member.filename)

            if member_path.is_absolute() or ".." in member_path.parts:
                raise ValueError("Unsafe path found in ZIP archive.")

            if not member_path.parts:
                continue

            if any(part in IGNORED_DIRS for part in member_path.parts):
                continue

            total_size += member.file_size

            if total_size > MAX_UNCOMPRESSED_SIZE:
                raise ValueError("Repository exceeds the 100 MB limit.")

            target = (
                destination_path / Path(*member_path.parts)
            ).resolve()

            if not target.is_relative_to(destination_path):
                raise ValueError("Unsafe extraction path.")

            target.parent.mkdir(parents=True, exist_ok=True)

            with archive.open(member) as source:
                with target.open("wb") as output:
                    output.write(source.read())

            extracted_files.append(
                str(target.relative_to(destination_path))
            )

    return {
        "message": "Repository extracted successfully",
        "file_count": len(extracted_files),
        "files": extracted_files
    }

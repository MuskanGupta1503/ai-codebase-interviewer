
from pathlib import Path

SUPPORTED_EXTENSIONS = {
    ".py", ".java", ".cpp", ".c", ".h",
    ".js", ".ts", ".tsx", ".jsx",
    ".go", ".rs", ".kt", ".swift"
}

IGNORED_DIRS = {
    ".git", ".venv", "venv",
    "node_modules", "__pycache__"
}


def index_repository(repository_path: str, chunk_size: int = 40) -> list:

    root = Path(repository_path)
    chunks = []

    for file in root.rglob("*"):

        if not file.is_file():
            continue

        if file.suffix not in SUPPORTED_EXTENSIONS:
            continue

        if any(part in IGNORED_DIRS for part in file.parts):
            continue

        try:
            content = file.read_text(
                encoding="utf-8",
                errors="ignore"
            )
        except OSError:
            continue

        lines = content.splitlines()

        for start in range(0, len(lines), chunk_size):

            end = min(start + chunk_size, len(lines))

            chunk = {
                "file": str(file.relative_to(root)),
                "start_line": start + 1,
                "end_line": end,
                "content": "\n".join(lines[start:end])
            }

            chunks.append(chunk)

    return chunks

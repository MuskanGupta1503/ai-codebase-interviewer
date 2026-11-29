
from pathlib import Path
from collections import Counter

LANGUAGE_MAP = {
    ".py": "Python",
    ".java": "Java",
    ".cpp": "C++",
    ".c": "C",
    ".h": "C/C++",
    ".hpp": "C++",
    ".js": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".jsx": "JavaScript",
    ".go": "Go",
    ".rs": "Rust",
    ".kt": "Kotlin",
    ".swift": "Swift",
    ".rb": "Ruby",
    ".php": "PHP"
}

IMPORTANT_FILES = {
    "requirements.txt",
    "pyproject.toml",
    "package.json",
    "pom.xml",
    "build.gradle",
    "Cargo.toml",
    "go.mod",
    "Dockerfile",
    "README.md",
    "Makefile"
}

ENTRY_POINTS = {
    "main.py",
    "app.py",
    "server.py",
    "manage.py",
    "main.java",
    "Main.java",
    "index.js",
    "index.ts",
    "index.html",
    "main.cpp",
    "main.go"
}


def analyze_repository(repository_path: str) -> dict:

    root = Path(repository_path)

    if not root.exists():
        raise ValueError("Repository path does not exist.")

    language_counts = Counter()
    important_files = []
    entry_points = []
    all_files = []

    for file in root.rglob("*"):

        if not file.is_file():
            continue

        if any(
            part in {".git", ".venv", "venv", "node_modules", "__pycache__"}
            for part in file.parts
        ):
            continue

        all_files.append(file)

        if file.suffix in LANGUAGE_MAP:
            language_counts[LANGUAGE_MAP[file.suffix]] += 1

        if file.name in IMPORTANT_FILES:
            important_files.append(str(file.relative_to(root)))

        if file.name in ENTRY_POINTS:
            entry_points.append(str(file.relative_to(root)))

    return {
        "total_files": len(all_files),
        "languages": dict(language_counts),
        "important_files": important_files,
        "entry_points": entry_points
    }

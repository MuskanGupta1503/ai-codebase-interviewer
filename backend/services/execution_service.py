import os
import sys
import time
import subprocess
from pathlib import Path


MAX_TIMEOUT = 60
MAX_OUTPUT = 20000
IGNORED_DIRS = {
    ".git", ".venv", "venv", "__pycache__",
    "node_modules", ".idea", ".pytest_cache"
}


def _resolve_target(root: Path, relative_path: str, must_exist=True):
    if not relative_path:
        raise ValueError("A file or test path is required.")

    candidate = Path(relative_path)

    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("Invalid repository-relative path.")

    if any(part in IGNORED_DIRS for part in candidate.parts):
        raise ValueError("Execution from ignored directories is forbidden.")

    root = root.resolve()
    target = (root / candidate).resolve()

    try:
        target.relative_to(root)
    except ValueError:
        raise ValueError("Execution outside the repository is forbidden.")

    current = root
    for part in candidate.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Symlinks cannot be executed.")

    if must_exist and not target.exists():
        raise ValueError("The requested path does not exist.")

    return target


def _safe_environment(root: Path):
    # Do not forward API keys or other secrets into repository processes.
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "PYTHONPATH": str(root),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }

    return env


def _run(root: Path, command: list, timeout: int):
    started = time.monotonic()

    try:
        completed = subprocess.run(
            command,
            cwd=str(root),
            env=_safe_environment(root),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            shell=False,
            check=False,
        )

        stdout = completed.stdout or ""
        stderr = completed.stderr or ""

        return {
            "status": "completed",
            "command": command,
            "exit_code": completed.returncode,
            "duration_seconds": round(time.monotonic() - started, 3),
            "stdout": stdout[-MAX_OUTPUT:],
            "stderr": stderr[-MAX_OUTPUT:],
            "output_truncated": (
                len(stdout) > MAX_OUTPUT or len(stderr) > MAX_OUTPUT
            ),
            "timed_out": False,
        }

    except subprocess.TimeoutExpired as error:
        stdout = error.stdout or ""
        stderr = error.stderr or ""

        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")

        return {
            "status": "timeout",
            "command": command,
            "exit_code": None,
            "duration_seconds": round(time.monotonic() - started, 3),
            "stdout": str(stdout)[-MAX_OUTPUT:],
            "stderr": str(stderr)[-MAX_OUTPUT:],
            "output_truncated": (
                len(str(stdout)) > MAX_OUTPUT
                or len(str(stderr)) > MAX_OUTPUT
            ),
            "timed_out": True,
        }


def run_repository_task(repository_path, action, target="", timeout=30):
    root = Path(repository_path).resolve()

    if not root.is_dir():
        raise ValueError("Repository directory does not exist.")

    timeout = max(1, min(int(timeout), MAX_TIMEOUT))

    if action == "run_file":
        file_path = _resolve_target(root, target)

        if not file_path.is_file() or file_path.suffix != ".py":
            raise ValueError("Only existing Python files can be executed.")

        command = [sys.executable, "-u", str(file_path)]

    elif action == "pytest":
        if target:
            test_path = _resolve_target(root, target)
            if not test_path.exists():
                raise ValueError("Test target does not exist.")
            if not (test_path.is_file() or test_path.is_dir()):
                raise ValueError("Invalid pytest target.")
            target_arg = str(test_path)
        else:
            target_arg = "."

        command = [sys.executable, "-m", "pytest", "-q", target_arg]

    else:
        raise ValueError("Unsupported execution action.")

    return _run(root, command, timeout)

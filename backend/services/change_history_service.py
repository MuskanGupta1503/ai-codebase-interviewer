import difflib
import hashlib
import os
import sqlite3
import tempfile
import uuid

from datetime import datetime, timezone
from pathlib import Path

from backend.services.repository_registry import (
    REPOSITORY_REGISTRY_PATH,
    get_repository,
)


IGNORED_DIRS = {
    ".git", ".venv", "venv", "__pycache__",
    "node_modules", ".idea", ".pytest_cache"
}

SENSITIVE_NAMES = {
    ".env", "id_rsa", "id_ed25519",
    "credentials.json", "service-account.json"
}

SENSITIVE_EXTENSIONS = {".pem", ".key", ".p12", ".pfx"}


def _connect():
    connection = sqlite3.connect(str(REPOSITORY_REGISTRY_PATH))
    connection.row_factory = sqlite3.Row
    return connection


def initialize_history():
    with _connect() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS code_change_history (
                change_id TEXT PRIMARY KEY,
                repository_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'applied'
            )
        """)

        connection.execute("""
            CREATE TABLE IF NOT EXISTS code_change_history_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                change_id TEXT NOT NULL,
                path TEXT NOT NULL,
                action TEXT NOT NULL,
                before_exists INTEGER NOT NULL,
                before_content TEXT,
                after_exists INTEGER NOT NULL,
                after_content TEXT,
                reverted INTEGER NOT NULL DEFAULT 0,
                UNIQUE(change_id, path)
            )
        """)

        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_change_history_repository
            ON code_change_history(repository_id, created_at)
        """)

        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_change_history_files
            ON code_change_history_files(change_id)
        """)


def _repository_root(repository_id):
    repository = get_repository(repository_id)

    if not repository:
        raise ValueError("Repository not found.")

    root = Path(repository["repository_path"]).resolve()

    if not root.is_dir():
        raise ValueError("Repository directory does not exist.")

    return root


def _safe_target(root, relative_path):
    if not isinstance(relative_path, str) or not relative_path:
        raise ValueError("Invalid history file path.")

    candidate = Path(relative_path)

    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("Unsafe history file path.")

    if any(part in IGNORED_DIRS for part in candidate.parts):
        raise ValueError("History operation targets an ignored directory.")

    current = root

    for part in candidate.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Symlink paths are not allowed.")

    target = current.resolve()

    if not target.is_relative_to(root):
        raise ValueError("History path escapes repository.")

    if target.name.lower() in SENSITIVE_NAMES:
        raise ValueError("Sensitive files cannot be restored.")

    if target.name.lower().startswith(".env.") and target.name != ".env.example":
        raise ValueError("Sensitive environment files cannot be restored.")

    if target.suffix.lower() in SENSITIVE_EXTENSIONS:
        raise ValueError("Sensitive files cannot be restored.")

    return target


def _hash(content):
    if content is None:
        return None
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _read_snapshot(target):
    if not target.exists():
        return False, None

    if not target.is_file():
        raise RuntimeError("History target is not a regular file.")

    if target.stat().st_size > 1_000_000:
        raise RuntimeError("History target exceeds 1 MB.")

    return True, target.read_text(encoding="utf-8")


def _matches_snapshot(target, exists, content):
    current_exists, current_content = _read_snapshot(target)

    return (
        current_exists == bool(exists)
        and current_content == content
    )


def _apply_snapshot(target, exists, content):
    if exists:
        if not isinstance(content, str):
            raise ValueError("Invalid historical file contents.")

        if not target.parent.is_dir():
            raise RuntimeError("Parent directory no longer exists.")

        fd, name = tempfile.mkstemp(dir=str(target.parent))

        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())

            os.replace(name, target)

        finally:
            if os.path.exists(name):
                os.unlink(name)

    else:
        if target.exists():
            if not target.is_file():
                raise RuntimeError("Cannot remove a non-file history target.")
            target.unlink()


def record_change(repository_id, files):
    """Persist snapshots after an approved change has been applied."""
    if not files:
        return None

    if len(files) > 10:
        raise ValueError("Maximum 10 files per history entry.")

    initialize_history()

    change_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()

    root = _repository_root(repository_id)
    prepared = []
    seen = set()

    for item in files:
        relative = item["path"]

        if relative in seen:
            raise ValueError("Duplicate history path.")
        seen.add(relative)

        target = _safe_target(root, relative)
        before_exists = item["before_content"] is not None
        after_exists = item["after_content"] is not None

        # Verify that the actual post-application state matches the
        # snapshot we're about to record.
        if not _matches_snapshot(
            target, after_exists, item["after_content"]
        ):
            raise RuntimeError(
                "File changed before history could be recorded: " + relative
            )

        prepared.append((
            relative,
            item["action"],
            int(before_exists),
            item["before_content"],
            int(after_exists),
            item["after_content"],
        ))

    with _connect() as connection:
        connection.execute("""
            INSERT INTO code_change_history
            (change_id, repository_id, created_at, status)
            VALUES (?, ?, ?, 'applied')
        """, (change_id, repository_id, created_at))

        connection.executemany("""
            INSERT INTO code_change_history_files (
                change_id, path, action,
                before_exists, before_content,
                after_exists, after_content
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, [
            (change_id, *item) for item in prepared
        ])

    return change_id


def get_change_history(repository_id, limit=50):
    initialize_history()

    limit = max(1, min(int(limit), 200))

    with _connect() as connection:
        rows = connection.execute("""
            SELECT
                h.change_id,
                h.created_at,
                h.status,
                COUNT(f.id) AS total_files,
                SUM(f.reverted) AS reverted_files
            FROM code_change_history h
            LEFT JOIN code_change_history_files f
                ON f.change_id = h.change_id
            WHERE h.repository_id = ?
            GROUP BY h.change_id
            ORDER BY h.created_at DESC
            LIMIT ?
        """, (repository_id, limit)).fetchall()

    return [dict(row) for row in rows]


def get_change_details(repository_id, change_id):
    initialize_history()

    with _connect() as connection:
        history = connection.execute("""
            SELECT * FROM code_change_history
            WHERE change_id = ? AND repository_id = ?
        """, (change_id, repository_id)).fetchone()

        if not history:
            raise ValueError("Change history entry not found.")

        files = connection.execute("""
            SELECT * FROM code_change_history_files
            WHERE change_id = ?
            ORDER BY path
        """, (change_id,)).fetchall()

    result = []

    for row in files:
        item = dict(row)

        before = item["before_content"] or ""
        after = item["after_content"] or ""

        item["diff"] = "".join(difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile="a/" + item["path"] if item["before_exists"] else "/dev/null",
            tofile="b/" + item["path"] if item["after_exists"] else "/dev/null"
        ))

        result.append(item)

    return {
        "change_id": change_id,
        "created_at": history["created_at"],
        "status": history["status"],
        "files": result
    }


def _restore_files(repository_id, rows):
    root = _repository_root(repository_id)
    targets = []

    # Validate every path and every current state before modifying anything.
    for row in rows:
        target = _safe_target(root, row["path"])

        if not _matches_snapshot(
            target,
            row["after_exists"],
            row["after_content"]
        ):
            raise RuntimeError(
                "File changed since the recorded change: " + row["path"]
            )

        current_exists, current_content = _read_snapshot(target)

        targets.append((
            row,
            target,
            current_exists,
            current_content
        ))

    restored = []

    try:
        for row, target, current_exists, current_content in targets:
            _apply_snapshot(
                target,
                bool(row["before_exists"]),
                row["before_content"]
            )
            restored.append((target, current_exists, current_content))

    except Exception:
        # Roll back any partially completed restoration.
        for target, current_exists, current_content in reversed(restored):
            try:
                _apply_snapshot(target, current_exists, current_content)
            except Exception:
                pass
        raise

    return targets


def _update_reverted(repository_id, change_id, file_ids):
    with _connect() as connection:
        connection.executemany("""
            UPDATE code_change_history_files
            SET reverted = 1
            WHERE id = ? AND change_id = ?
        """, [(file_id, change_id) for file_id in file_ids])

        remaining = connection.execute("""
            SELECT COUNT(*)
            FROM code_change_history_files
            WHERE change_id = ? AND reverted = 0
        """, (change_id,)).fetchone()[0]

        connection.execute("""
            UPDATE code_change_history
            SET status = ?
            WHERE change_id = ? AND repository_id = ?
        """, (
            "undone" if remaining == 0 else "partial",
            change_id,
            repository_id
        ))


def undo_last_change(repository_id):
    initialize_history()

    with _connect() as connection:
        history = connection.execute("""
            SELECT change_id
            FROM code_change_history
            WHERE repository_id = ?
              AND status IN ('applied', 'partial')
            ORDER BY created_at DESC
            LIMIT 1
        """, (repository_id,)).fetchone()

        if not history:
            return {"status": "nothing_to_undo"}

        change_id = history["change_id"]

        rows = connection.execute("""
            SELECT * FROM code_change_history_files
            WHERE change_id = ? AND reverted = 0
            ORDER BY id DESC
        """, (change_id,)).fetchall()

    if not rows:
        return {"status": "nothing_to_undo"}

    rows = [dict(row) for row in rows]

    _restore_files(repository_id, rows)

    _update_reverted(
        repository_id,
        change_id,
        [row["id"] for row in rows]
    )

    return {
        "status": "undone",
        "change_id": change_id,
        "restored_files": [row["path"] for row in rows]
    }


def revert_change_file(repository_id, change_id, relative_path):
    initialize_history()

    with _connect() as connection:
        history = connection.execute("""
            SELECT change_id FROM code_change_history
            WHERE change_id = ? AND repository_id = ?
        """, (change_id, repository_id)).fetchone()

        if not history:
            raise ValueError("Change history entry not found.")

        row = connection.execute("""
            SELECT * FROM code_change_history_files
            WHERE change_id = ? AND path = ?
        """, (change_id, relative_path)).fetchone()

    if not row:
        raise ValueError("File is not part of this change.")

    row = dict(row)

    if row["reverted"]:
        return {"status": "already_reverted", "path": relative_path}

    _restore_files(repository_id, [row])

    _update_reverted(repository_id, change_id, [row["id"]])

    return {
        "status": "reverted",
        "change_id": change_id,
        "path": relative_path
    }

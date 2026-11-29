import json
import sqlite3
from datetime import datetime, timezone

from backend.config import REPOSITORY_REGISTRY_PATH


def get_connection():
    connection = sqlite3.connect(str(REPOSITORY_REGISTRY_PATH))
    connection.row_factory = sqlite3.Row
    return connection


def initialize_registry():
    with get_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS repositories (
                repository_id TEXT PRIMARY KEY,
                repository_path TEXT NOT NULL,
                indexed INTEGER NOT NULL DEFAULT 0,
                index_stats TEXT,
                created_at TEXT NOT NULL
            )
        """)


def register_repository(repository_id, repository_path):
    initialize_registry()

    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO repositories (
                repository_id, repository_path, indexed, index_stats, created_at
            )
            VALUES (?, ?, 0, NULL, ?)
            """,
            (
                repository_id,
                str(repository_path),
                datetime.now(timezone.utc).isoformat()
            )
        )


def get_repository(repository_id):
    initialize_registry()

    with get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM repositories WHERE repository_id = ?",
            (repository_id,)
        ).fetchone()

    if row is None:
        return None

    result = dict(row)
    result["indexed"] = bool(result["indexed"])
    result["index_stats"] = (
        json.loads(result["index_stats"])
        if result["index_stats"] else None
    )
    return result


def mark_repository_indexed(repository_id, stats):
    initialize_registry()

    with get_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE repositories
            SET indexed = 1, index_stats = ?
            WHERE repository_id = ?
            """,
            (json.dumps(stats), repository_id)
        )

        if cursor.rowcount == 0:
            raise ValueError("Repository not found in registry.")


def list_repositories():
    initialize_registry()

    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT repository_id, repository_path, indexed,
                   index_stats, created_at
            FROM repositories
            ORDER BY created_at DESC
            """
        ).fetchall()

    results = []

    for row in rows:
        item = dict(row)
        item["indexed"] = bool(item["indexed"])
        item["index_stats"] = (
            json.loads(item["index_stats"])
            if item["index_stats"] else None
        )
        results.append(item)

    return results


def mark_repository_unindexed(repository_id):
    """Mark a repository unavailable for queries after indexing failure."""

    initialize_registry()

    with get_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE repositories
            SET indexed = 0, index_stats = NULL
            WHERE repository_id = ?
            """,
            (repository_id,)
        )

        if cursor.rowcount == 0:
            raise ValueError("Repository not found in registry.")


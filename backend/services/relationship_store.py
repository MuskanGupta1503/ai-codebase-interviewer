import sqlite3
from pathlib import Path

from backend.config import SQLITE_DB_PATH

DB_PATH = str(SQLITE_DB_PATH)


def get_connection():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(DB_PATH)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS code_relationships (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            repository_id TEXT NOT NULL,
            file TEXT NOT NULL,
            caller TEXT NOT NULL,
            callee TEXT NOT NULL,
            line INTEGER,
            classification TEXT NOT NULL,
            resolved_callee TEXT
        )
    """)

    columns = {
        row[1]
        for row in connection.execute(
            "PRAGMA table_info(code_relationships)"
        ).fetchall()
    }

    if "resolved_callee" not in columns:
        connection.execute("""
            ALTER TABLE code_relationships
            ADD COLUMN resolved_callee TEXT
        """)

    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_relationship_repo
        ON code_relationships(repository_id)
    """)

    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_relationship_resolved
        ON code_relationships(repository_id, resolved_callee)
    """)

    connection.commit()
    return connection


def store_relationships(repository_id, relationships):
    """Replace stored relationships for one repository."""

    connection = get_connection()

    try:
        connection.execute(
            "DELETE FROM code_relationships WHERE repository_id = ?",
            (repository_id,)
        )

        for relationship in relationships:
            resolved_callee = relationship.get(
                "resolved_callee",
                relationship["callee"]
            )

            connection.execute(
                """
                INSERT INTO code_relationships (
                    repository_id,
                    file,
                    caller,
                    callee,
                    line,
                    classification,
                    resolved_callee
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    repository_id,
                    relationship["file"],
                    relationship["caller"],
                    relationship["callee"],
                    relationship["line"],
                    relationship["classification"],
                    resolved_callee
                )
            )

        connection.commit()

    finally:
        connection.close()


def get_relationships(repository_id):
    """Retrieve all stored relationships for a repository."""

    connection = get_connection()

    try:
        rows = connection.execute(
            """
            SELECT
                file,
                caller,
                callee,
                line,
                classification,
                resolved_callee
            FROM code_relationships
            WHERE repository_id = ?
            ORDER BY file, line
            """,
            (repository_id,)
        ).fetchall()

    finally:
        connection.close()

    return [
        {
            "file": row[0],
            "caller": row[1],
            "callee": row[2],
            "line": row[3],
            "classification": row[4],
            "resolved_callee": row[5] or row[2]
        }
        for row in rows
    ]


def clear_repository_relationships(repository_id):
    """Remove all call relationships belonging to a repository."""
    connection = get_connection()

    try:
        connection.execute(
            "DELETE FROM code_relationships WHERE repository_id = ?",
            (repository_id,)
        )
        connection.commit()
    finally:
        connection.close()

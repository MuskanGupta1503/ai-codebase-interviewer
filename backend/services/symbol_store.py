from backend.config import SQLITE_DB_PATH
from pathlib import Path
import sqlite3

DB_PATH = str(SQLITE_DB_PATH)


def initialize_symbol_table():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(DB_PATH) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS repository_symbols (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                repository_id TEXT NOT NULL,
                name TEXT NOT NULL,
                file TEXT NOT NULL,
                start_line INTEGER NOT NULL,
                end_line INTEGER NOT NULL,
                type TEXT NOT NULL
            )
        """)

        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_symbols_repository_name
            ON repository_symbols(repository_id, name)
        """)


def store_symbols(repository_id, symbols):
    initialize_symbol_table()

    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            "DELETE FROM repository_symbols WHERE repository_id = ?",
            (repository_id,)
        )

        connection.executemany("""
            INSERT INTO repository_symbols
            (repository_id, name, file, start_line, end_line, type)
            VALUES (?, ?, ?, ?, ?, ?)
        """, [
            (
                repository_id,
                symbol["name"],
                symbol["file"],
                symbol["start_line"],
                symbol["end_line"],
                symbol["type"]
            )
            for symbol in symbols
        ])


def search_symbols(repository_id, query):
    initialize_symbol_table()

    with sqlite3.connect(DB_PATH) as connection:
        connection.row_factory = sqlite3.Row

        rows = connection.execute("""
            SELECT name, file, start_line, end_line, type
            FROM repository_symbols
            WHERE repository_id = ?
              AND name LIKE ?
            ORDER BY
                CASE WHEN name = ? THEN 0 ELSE 1 END,
                name
        """, (repository_id, f"%{query}%", query)).fetchall()

    return [dict(row) for row in rows]


def clear_repository_symbols(repository_id):
    """Remove all symbols belonging to a repository."""
    initialize_symbol_table()

    with sqlite3.connect(DB_PATH) as connection:
        connection.execute(
            "DELETE FROM repository_symbols WHERE repository_id = ?",
            (repository_id,)
        )

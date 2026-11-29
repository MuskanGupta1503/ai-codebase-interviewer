from backend.config import SQLITE_DB_PATH

import sqlite3
import re
from pathlib import Path

DB_PATH = str(SQLITE_DB_PATH)

STOP_WORDS = {
    "which", "what", "where", "when", "why", "how",
    "does", "do", "did", "is", "are", "was", "were",
    "the", "a", "an", "this", "that", "these", "those",
    "in", "on", "at", "to", "of", "for", "from",
    "and", "or", "with", "by", "it", "its",
    "application", "function", "code", "repository"
}


def expand_identifiers(text):
    parts = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text)
    expanded = []

    for part in parts:
        expanded.append(part)

        split_parts = re.sub(
            r"([a-z0-9])([A-Z])",
            r"\1 \2",
            part
        )

        expanded.extend(
            re.split(r"[_\s]+", split_parts)
        )

    return expanded


def get_connection():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(DB_PATH)

    connection.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS code_chunks
        USING fts5(
            repository_id UNINDEXED,
            file,
            name,
            type,
            content,
            search_text,
            start_line UNINDEXED,
            end_line UNINDEXED
        )
    """)

    return connection


def store_keyword_chunks(repository_id, chunks):
    connection = get_connection()

    connection.execute(
        "DELETE FROM code_chunks WHERE repository_id = ?",
        (repository_id,)
    )

    for chunk in chunks:
        original_content = chunk["content"]

        identifier_terms = expand_identifiers(
            original_content.replace(".", " ")
        )

        searchable_content = (
            original_content + " " + " ".join(identifier_terms)
        )

        connection.execute(
            """
            INSERT INTO code_chunks
            (
                repository_id, file, name, type,
                content, search_text, start_line, end_line
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                repository_id,
                chunk["file"],
                chunk.get("name", "unknown"),
                chunk.get("type", "code"),
                original_content,
                searchable_content,
                chunk.get("start_line"),
                chunk.get("end_line")
            )
        )

    connection.commit()
    connection.close()


def search_keyword_code(repository_id, question, top_k=5):
    connection = get_connection()

    terms = expand_identifiers(question)

    terms = [
        term for term in terms
        if term.lower() not in STOP_WORDS
    ]

    if not terms:
        connection.close()
        return []

    search_query = " OR ".join(
        '"' + term.replace('"', '""') + '"'
        for term in set(terms)
    )

    try:
        rows = connection.execute(
            """
            SELECT
                file, name, type, content,
                start_line, end_line,
                bm25(code_chunks, 0, 1, 5, 1, 1, 1, 0, 0)
            FROM code_chunks
            WHERE code_chunks MATCH ?
              AND repository_id = ?
            ORDER BY 7
            LIMIT ?
            """,
            (search_query, repository_id, top_k)
        ).fetchall()

    except sqlite3.OperationalError:
        rows = []

    connection.close()

    return [
        {
            "file": row[0],
            "name": row[1],
            "type": row[2],
            "content": row[3],
            "start_line": row[4],
            "end_line": row[5],
            "score": row[6]
        }
        for row in rows
    ]


def clear_repository_keyword_chunks(repository_id):
    """Remove all keyword records belonging to a repository."""
    connection = get_connection()

    try:
        connection.execute(
            "DELETE FROM code_chunks WHERE repository_id = ?",
            (repository_id,)
        )
        connection.commit()
    finally:
        connection.close()

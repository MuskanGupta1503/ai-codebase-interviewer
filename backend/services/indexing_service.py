from pathlib import Path
import logging

from backend.services.ast_indexer import (
    index_python_repository,
    index_python_call_relationships
)
from backend.services.vector_store import (
    store_chunks,
    clear_repository_chunks
)
from backend.services.keyword_search import (
    store_keyword_chunks,
    clear_repository_keyword_chunks
)
from backend.services.relationship_store import (
    store_relationships,
    clear_repository_relationships
)
from backend.services.code_relationships import classify_calls
from backend.services.repository_metadata import extract_repository_metadata
from backend.services.symbol_store import (
    store_symbols,
    clear_repository_symbols
)


logger = logging.getLogger(__name__)


def build_symbol_table(chunks):
    """Build a symbol table containing classes, functions and methods."""

    return [
        {
            "name": chunk["name"],
            "file": chunk["file"],
            "start_line": chunk["start_line"],
            "end_line": chunk["end_line"],
            "type": chunk["type"]
        }
        for chunk in chunks
        if chunk["type"] in {"class", "function", "method"}
    ]


def clear_repository_index(repository_id):
    """Attempt to remove this repository's data from every index store."""

    cleanup_operations = [
        ("semantic", clear_repository_chunks),
        ("keyword", clear_repository_keyword_chunks),
        ("relationships", clear_repository_relationships),
        ("symbols", clear_repository_symbols)
    ]

    failures = []

    for store_name, cleanup in cleanup_operations:
        try:
            cleanup(repository_id)
        except Exception as error:
            failures.append(store_name)
            logger.exception(
                "Failed to clear %s index for repository %s",
                store_name,
                repository_id
            )

    if failures:
        logger.error(
            "Repository %s cleanup incomplete. Failed stores: %s",
            repository_id,
            ", ".join(failures)
        )

    return failures


def index_repository(repository_id, repository_path, embedding_model):
    """Run all repository indexing operations with failure cleanup."""

    root = Path(repository_path)

    if not root.exists() or not root.is_dir():
        raise ValueError(
            f"Repository directory does not exist: {repository_path}"
        )

    try:
        chunks = index_python_repository(str(root))
        symbols = build_symbol_table(chunks)
        metadata = extract_repository_metadata(str(root))

        semantic_count = store_chunks(
            repository_id, chunks, embedding_model
        )

        store_keyword_chunks(repository_id, chunks)

        relationships = index_python_call_relationships(str(root))

        classified_relationships = classify_calls(
            relationships,
            symbols,
            metadata
        )

        store_relationships(repository_id, classified_relationships)
        store_symbols(repository_id, symbols)

        return {
            "repository_id": repository_id,
            "repository_path": str(root),
            "chunks_indexed": len(chunks),
            "symbols_indexed": len(symbols),
            "semantic_records": semantic_count,
            "keyword_records": len(chunks),
            "relationships_indexed": len(classified_relationships),
            "internal_calls": sum(
                1 for item in classified_relationships
                if item["classification"] == "internal"
            ),
            "external_or_unresolved_calls": sum(
                1 for item in classified_relationships
                if item["classification"] == "external_or_unresolved"
            )
        }

    except Exception:
        logger.exception(
            "Indexing failed for repository %s. Starting cleanup.",
            repository_id
        )
        clear_repository_index(repository_id)
        raise

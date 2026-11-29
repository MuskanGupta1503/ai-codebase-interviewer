
import chromadb

from backend.services import (
    indexing_service,
    vector_store,
    keyword_search,
    relationship_store,
    symbol_store
)
from backend.services.keyword_search import search_keyword_code
from backend.services.relationship_store import get_relationships
from backend.services.symbol_store import search_symbols


class FakeEmbeddingModel:
    """Deterministic embedding model for integration tests."""

    def encode(self, text):
        import numpy as np
        return np.array([0.1] * 384, dtype=float)


def configure_isolated_stores(tmp_path, monkeypatch):
    """Redirect every persistent store to an isolated temporary directory."""

    database_path = tmp_path / "test_keyword_search.db"
    chroma_path = tmp_path / "chroma"

    monkeypatch.setattr(
        keyword_search,
        "DB_PATH",
        str(database_path)
    )

    monkeypatch.setattr(
        relationship_store,
        "DB_PATH",
        str(database_path)
    )

    monkeypatch.setattr(
        symbol_store,
        "DB_PATH",
        str(database_path)
    )

    monkeypatch.setattr(
        vector_store,
        "client",
        chromadb.PersistentClient(path=str(chroma_path))
    )

    return FakeEmbeddingModel()


def create_repository(root):
    root.mkdir(parents=True, exist_ok=True)

    (root / "helpers.py").write_text(
        "def calculate_total(a, b):\n"
        "    return a + b\n"
    )

    (root / "app.py").write_text(
        "from helpers import calculate_total\n\n"
        "def run():\n"
        "    return calculate_total(2, 3)\n"
    )

    (root / "main.py").write_text(
        "from app import run\n\n"
        "result = run()\n"
    )


def test_full_repository_indexing(tmp_path, monkeypatch):
    embedding_model = configure_isolated_stores(
        tmp_path, monkeypatch
    )

    repository_path = tmp_path / "sample_repository"
    create_repository(repository_path)

    result = indexing_service.index_repository(
        "integration_repo",
        repository_path,
        embedding_model
    )

    assert result["chunks_indexed"] > 0
    assert result["symbols_indexed"] == 2
    assert result["semantic_records"] == result["chunks_indexed"]
    assert result["keyword_records"] == result["chunks_indexed"]
    assert result["relationships_indexed"] == 2
    assert result["internal_calls"] == 2

    symbols = search_symbols(
        "integration_repo",
        "calculate_total"
    )
    assert len(symbols) == 1

    relationships = get_relationships("integration_repo")
    assert len(relationships) == 2

    keyword_results = search_keyword_code(
        "integration_repo",
        "calculate_total"
    )
    assert len(keyword_results) > 0

    collection = vector_store.get_collection("integration_repo")
    assert collection.count() == result["chunks_indexed"]


def test_reindexing_replaces_stale_records(tmp_path, monkeypatch):
    embedding_model = configure_isolated_stores(
        tmp_path, monkeypatch
    )

    repository_path = tmp_path / "changing_repository"
    repository_path.mkdir()

    source_file = repository_path / "app.py"

    source_file.write_text(
        "def legacy_function():\n"
        "    return legacy_dependency()\n"
    )

    indexing_service.index_repository(
        "reindex_repo",
        repository_path,
        embedding_model
    )

    assert search_symbols(
        "reindex_repo",
        "legacy_function"
    )

    source_file.write_text(
        "def fresh_function():\n"
        "    return 42\n"
    )

    result = indexing_service.index_repository(
        "reindex_repo",
        repository_path,
        embedding_model
    )

    assert not search_symbols(
        "reindex_repo",
        "legacy_function"
    )

    assert len(search_symbols(
        "reindex_repo",
        "fresh_function"
    )) == 1

    assert not search_keyword_code(
        "reindex_repo",
        "legacy_function"
    )

    relationships = get_relationships("reindex_repo")
    assert relationships == []

    collection = vector_store.get_collection("reindex_repo")
    assert collection.count() == result["chunks_indexed"]


def test_reindexing_empty_repository_clears_old_records(
    tmp_path, monkeypatch
):
    embedding_model = configure_isolated_stores(
        tmp_path, monkeypatch
    )

    repository_path = tmp_path / "becoming_empty"
    repository_path.mkdir()

    source_file = repository_path / "app.py"
    source_file.write_text(
        "def existing_function():\n"
        "    return old_dependency()\n"
    )

    indexing_service.index_repository(
        "empty_repo",
        repository_path,
        embedding_model
    )

    assert search_symbols(
        "empty_repo",
        "existing_function"
    )

    source_file.unlink()

    result = indexing_service.index_repository(
        "empty_repo",
        repository_path,
        embedding_model
    )

    assert result["chunks_indexed"] == 0
    assert result["symbols_indexed"] == 0
    assert result["semantic_records"] == 0
    assert result["keyword_records"] == 0
    assert result["relationships_indexed"] == 0

    assert search_symbols("empty_repo", "existing_function") == []
    assert search_keyword_code("empty_repo", "existing_function") == []
    assert get_relationships("empty_repo") == []

    collection = vector_store.get_collection("empty_repo")
    assert collection.count() == 0


def test_invalid_repository_path_raises_error(tmp_path):
    invalid_path = tmp_path / "does_not_exist"

    try:
        indexing_service.index_repository(
            "invalid_repo",
            invalid_path,
            FakeEmbeddingModel()
        )
    except ValueError as error:
        assert "Repository directory does not exist" in str(error)
    else:
        raise AssertionError("Expected ValueError for invalid repository path")

import io
import zipfile

import numpy as np
import chromadb
import pytest

from fastapi.testclient import TestClient


class FakeEmbeddingModel:
    def encode(self, text):
        return np.array([0.1] * 384, dtype=float)


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    from backend import main
    from backend.services import (
        vector_store,
        keyword_search,
        relationship_store,
        symbol_store,
        repository_registry
    )

    database_path = tmp_path / "test.db"

    monkeypatch.setattr(
        repository_registry,
        "REPOSITORY_REGISTRY_PATH",
        database_path
    )

    for module in [
        keyword_search,
        relationship_store,
        symbol_store
    ]:
        monkeypatch.setattr(module, "DB_PATH", str(database_path))

    monkeypatch.setattr(
        vector_store,
        "client",
        chromadb.PersistentClient(path=str(tmp_path / "chroma"))
    )

    repositories_dir = tmp_path / "repositories"
    repositories_dir.mkdir()

    monkeypatch.setattr(
        main,
        "REPOSITORIES_DIR",
        repositories_dir
    )

    monkeypatch.setattr(
        main,
        "get_embedding_model",
        lambda: FakeEmbeddingModel()
    )

    repository_registry.initialize_registry()

    with TestClient(main.app) as client:
        yield client


def create_test_zip():
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "sample/helpers.py",
            "def calculate_total(a, b):\n"
            "    return a + b\n"
        )

        archive.writestr(
            "sample/app.py",
            "from helpers import calculate_total\n\n"
            "def run():\n"
            "    return calculate_total(2, 3)\n"
        )

        archive.writestr(
            "sample/main.py",
            "from app import run\n\n"
            "result = run()\n"
        )

    buffer.seek(0)
    return buffer


def upload_test_repository(client):
    response = client.post(
        "/repositories/upload",
        files={
            "file": (
                "sample.zip",
                create_test_zip(),
                "application/zip"
            )
        }
    )

    assert response.status_code == 200
    return response.json()["repository_id"]


def test_api_home(api_client):
    response = api_client.get("/")

    assert response.status_code == 200
    assert response.json()["version"] == "0.2.0"


def test_upload_and_persistent_repository_listing(api_client):
    repository_id = upload_test_repository(api_client)

    response = api_client.get("/repositories")

    assert response.status_code == 200

    repositories = response.json()["repositories"]

    assert any(
        item["repository_id"] == repository_id
        for item in repositories
    )


def test_index_and_structural_endpoints(api_client):
    repository_id = upload_test_repository(api_client)

    index_response = api_client.post(
        f"/repositories/{repository_id}/index"
    )

    assert index_response.status_code == 200

    stats = index_response.json()

    assert stats["chunks_indexed"] > 0
    assert stats["symbols_indexed"] == 2
    assert stats["relationships_indexed"] == 2
    assert stats["internal_calls"] == 2

    symbol_response = api_client.get(
        f"/repositories/{repository_id}/symbols",
        params={"query": "calculate_total"}
    )

    assert symbol_response.status_code == 200
    assert len(symbol_response.json()["results"]) == 1

    callers_response = api_client.get(
        f"/repositories/{repository_id}/callers",
        params={"symbol_name": "calculate_total"}
    )

    assert callers_response.status_code == 200
    callers = callers_response.json()["direct_callers"]

    assert len(callers) == 1
    assert callers[0]["caller"] == "run"

    impact_response = api_client.get(
        f"/repositories/{repository_id}/impact",
        params={"symbol_name": "calculate_total"}
    )

    assert impact_response.status_code == 200
    assert "Impact analysis" in impact_response.json()["report"]


def test_query_before_indexing_returns_400(api_client):
    repository_id = upload_test_repository(api_client)

    response = api_client.get(
        f"/repositories/{repository_id}/symbols",
        params={"query": "calculate_total"}
    )

    assert response.status_code == 400


def test_unknown_repository_returns_404(api_client):
    response = api_client.post(
        "/repositories/unknown-repository/index"
    )

    assert response.status_code == 404


def test_non_zip_upload_is_rejected(api_client):
    response = api_client.post(
        "/repositories/upload",
        files={
            "file": (
                "sample.txt",
                b"not a zip",
                "text/plain"
            )
        }
    )

    assert response.status_code == 400



def test_oversized_upload_is_rejected(api_client, monkeypatch):
    from backend import main

    # Use a small limit to avoid creating a 50 MB test file.
    monkeypatch.setattr(main, "MAX_UPLOAD_SIZE", 16)

    response = api_client.post(
        "/repositories/upload",
        files={
            "file": (
                "large.zip",
                b"x" * 100,
                "application/zip"
            )
        }
    )

    assert response.status_code == 413
    assert "50 MB limit" in response.json()["detail"]


def test_empty_zip_upload_is_rejected(api_client):
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w"):
        pass

    buffer.seek(0)

    response = api_client.post(
        "/repositories/upload",
        files={
            "file": (
                "empty.zip",
                buffer,
                "application/zip"
            )
        }
    )

    assert response.status_code == 400
    assert "contains no files" in response.json()["detail"]


def test_malformed_zip_upload_is_rejected(api_client):
    response = api_client.post(
        "/repositories/upload",
        files={
            "file": (
                "malformed.zip",
                b"this is not a valid ZIP archive",
                "application/zip"
            )
        }
    )

    assert response.status_code == 400


def test_ask_endpoint_returns_answer_and_sources(api_client, monkeypatch):
    from backend import main

    repository_id = upload_test_repository(api_client)

    index_response = api_client.post(
        f"/repositories/{repository_id}/index"
    )
    assert index_response.status_code == 200

    expected_result = {
        "answer": "calculate_total adds two numbers.",
        "sources": [
            {
                "file": "sample/helpers.py",
                "start_line": 1,
                "end_line": 2,
                "name": "calculate_total",
                "type": "function",
                "rrf_score": 0.9
            }
        ]
    }

    monkeypatch.setattr(main, "get_llm", lambda: object())
    monkeypatch.setattr(
        main,
        "answer_repository_question",
        lambda **kwargs: expected_result
    )

    response = api_client.post(
        f"/repositories/{repository_id}/ask",
        json={
            "question": "What does calculate_total do?",
            "top_k": 5
        }
    )

    assert response.status_code == 200
    assert response.json() == expected_result


def test_ask_endpoint_rejects_unindexed_repository(api_client):
    repository_id = upload_test_repository(api_client)

    response = api_client.post(
        f"/repositories/{repository_id}/ask",
        json={"question": "Explain this repository"}
    )

    assert response.status_code == 400
    assert "not been indexed" in response.json()["detail"]


def test_ask_endpoint_rejects_invalid_question(api_client):
    response = api_client.post(
        "/repositories/any-repository/ask",
        json={"question": "Hi"}
    )

    assert response.status_code == 422


def test_ask_endpoint_returns_503_when_llm_is_unavailable(
    api_client,
    monkeypatch
):
    from backend import main

    repository_id = upload_test_repository(api_client)

    index_response = api_client.post(
        f"/repositories/{repository_id}/index"
    )
    assert index_response.status_code == 200

    def unavailable_llm():
        raise RuntimeError("LLM provider is not configured.")

    monkeypatch.setattr(main, "get_llm", unavailable_llm)

    response = api_client.post(
        f"/repositories/{repository_id}/ask",
        json={"question": "Explain calculate_total"}
    )

    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]


def test_index_endpoint_hides_internal_errors(api_client, monkeypatch):
    from backend import main

    repository_id = upload_test_repository(api_client)

    def failing_indexer(**kwargs):
        raise RuntimeError("SECRET_INTERNAL_DATABASE_PATH")

    monkeypatch.setattr(main, "index_repository", failing_indexer)

    response = api_client.post(
        f"/repositories/{repository_id}/index"
    )

    assert response.status_code == 500
    assert response.json()["detail"] == (
        "Repository indexing failed. Please try again."
    )
    assert "SECRET_INTERNAL_DATABASE_PATH" not in response.text


def test_ask_endpoint_hides_internal_errors(api_client, monkeypatch):
    from backend import main

    repository_id = upload_test_repository(api_client)

    index_response = api_client.post(
        f"/repositories/{repository_id}/index"
    )
    assert index_response.status_code == 200

    monkeypatch.setattr(main, "get_llm", lambda: object())

    def failing_qa(**kwargs):
        raise ValueError("SECRET_INTERNAL_MODEL_ERROR")

    monkeypatch.setattr(
        main,
        "answer_repository_question",
        failing_qa
    )

    response = api_client.post(
        f"/repositories/{repository_id}/ask",
        json={"question": "Explain calculate_total"}
    )

    assert response.status_code == 500
    assert response.json()["detail"] == (
        "Question answering failed. Please try again."
    )
    assert "SECRET_INTERNAL_MODEL_ERROR" not in response.text

def test_upload_empty_zip_does_not_register_repository(api_client):
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w"):
        pass

    buffer.seek(0)

    response = api_client.post(
        "/repositories/upload",
        files={"file": ("empty.zip", buffer, "application/zip")}
    )

    assert response.status_code == 400
    assert api_client.get("/repositories").json()["repositories"] == []


def test_upload_empty_zip_cleans_extraction_directory(api_client):
    from backend import main

    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w"):
        pass

    buffer.seek(0)

    response = api_client.post(
        "/repositories/upload",
        files={"file": ("empty.zip", buffer, "application/zip")}
    )

    assert response.status_code == 400
    assert list(main.REPOSITORIES_DIR.iterdir()) == []


def test_index_failure_does_not_mark_repository_indexed(
    api_client,
    monkeypatch
):
    from backend import main
    from backend.services import repository_registry

    repository_id = upload_test_repository(api_client)

    def failing_indexer(**kwargs):
        raise RuntimeError("simulated indexing failure")

    monkeypatch.setattr(main, "index_repository", failing_indexer)

    response = api_client.post(
        f"/repositories/{repository_id}/index"
    )

    assert response.status_code == 500

    repository = repository_registry.get_repository(repository_id)

    assert repository["indexed"] is False
    assert repository["index_stats"] is None


def test_repository_can_be_indexed_after_failure(
    api_client,
    monkeypatch
):
    from backend import main
    from backend.services import repository_registry

    repository_id = upload_test_repository(api_client)

    def failing_indexer(**kwargs):
        raise RuntimeError("temporary failure")

    monkeypatch.setattr(main, "index_repository", failing_indexer)

    failed_response = api_client.post(
        f"/repositories/{repository_id}/index"
    )

    assert failed_response.status_code == 500
    assert repository_registry.get_repository(repository_id)["indexed"] is False

    expected_stats = {
        "repository_id": repository_id,
        "chunks_indexed": 3,
        "symbols_indexed": 2,
        "relationships_indexed": 1,
        "internal_calls": 1,
        "external_or_unresolved_calls": 0
    }

    monkeypatch.setattr(
        main,
        "index_repository",
        lambda **kwargs: expected_stats
    )

    retry_response = api_client.post(
        f"/repositories/{repository_id}/index"
    )

    assert retry_response.status_code == 200

    repository = repository_registry.get_repository(repository_id)

    assert repository["indexed"] is True
    assert repository["index_stats"] == expected_stats


def test_reindexing_updates_registry_stats(api_client, monkeypatch):
    from backend import main
    from backend.services import repository_registry

    repository_id = upload_test_repository(api_client)

    stats_sequence = [
        {
            "repository_id": repository_id,
            "chunks_indexed": 2,
            "symbols_indexed": 1,
            "relationships_indexed": 0
        },
        {
            "repository_id": repository_id,
            "chunks_indexed": 5,
            "symbols_indexed": 3,
            "relationships_indexed": 2
        }
    ]

    def fake_indexer(**kwargs):
        return stats_sequence.pop(0)

    monkeypatch.setattr(main, "index_repository", fake_indexer)

    first = api_client.post(
        f"/repositories/{repository_id}/index"
    )
    second = api_client.post(
        f"/repositories/{repository_id}/index"
    )

    assert first.status_code == 200
    assert second.status_code == 200

    repository = repository_registry.get_repository(repository_id)

    assert repository["indexed"] is True
    assert repository["index_stats"]["chunks_indexed"] == 5
    assert repository["index_stats"]["symbols_indexed"] == 3


def test_symbol_search_rejects_blank_query(api_client):
    repository_id = upload_test_repository(api_client)

    api_client.post(f"/repositories/{repository_id}/index")

    response = api_client.get(
        f"/repositories/{repository_id}/symbols",
        params={"query": "   "}
    )

    assert response.status_code == 400


def test_symbol_search_requires_query_parameter(api_client):
    repository_id = upload_test_repository(api_client)

    api_client.post(f"/repositories/{repository_id}/index")

    response = api_client.get(
        f"/repositories/{repository_id}/symbols"
    )

    assert response.status_code == 422


def test_ask_rejects_top_k_above_maximum(api_client):
    response = api_client.post(
        "/repositories/unknown/ask",
        json={
            "question": "Explain this repository",
            "top_k": 16
        }
    )

    assert response.status_code == 422


def test_ask_rejects_top_k_below_minimum(api_client):
    response = api_client.post(
        "/repositories/unknown/ask",
        json={
            "question": "Explain this repository",
            "top_k": 0
        }
    )

    assert response.status_code == 422


def test_ask_unknown_repository_returns_404(api_client):
    response = api_client.post(
        "/repositories/unknown-repository/ask",
        json={"question": "Explain this repository"}
    )

    assert response.status_code == 404


def test_exact_symbol_search_returns_empty_for_missing_symbol(
    api_client
):
    repository_id = upload_test_repository(api_client)

    index_response = api_client.post(
        f"/repositories/{repository_id}/index"
    )
    assert index_response.status_code == 200

    response = api_client.get(
        f"/repositories/{repository_id}/symbols/does_not_exist"
    )

    assert response.status_code == 200
    assert response.json()["results"] == []


def test_failed_reindex_revokes_previous_indexed_status(
    api_client,
    monkeypatch
):
    from backend import main
    from backend.services import repository_registry

    repository_id = upload_test_repository(api_client)

    previous_stats = {
        "repository_id": repository_id,
        "chunks_indexed": 10,
        "symbols_indexed": 5
    }

    repository_registry.mark_repository_indexed(
        repository_id,
        previous_stats
    )

    assert repository_registry.get_repository(
        repository_id
    )["indexed"] is True

    def failing_indexer(**kwargs):
        raise RuntimeError("simulated re-index failure")

    monkeypatch.setattr(
        main,
        "index_repository",
        failing_indexer
    )

    response = api_client.post(
        f"/repositories/{repository_id}/index"
    )

    assert response.status_code == 500

    repository = repository_registry.get_repository(repository_id)

    assert repository["indexed"] is False
    assert repository["index_stats"] is None

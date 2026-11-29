
import pytest

from backend.services import indexing_service


@pytest.mark.parametrize(
    "failing_stage",
    [
        "store_chunks",
        "store_keyword_chunks",
        "store_relationships",
        "store_symbols"
    ]
)
def test_indexing_failure_clears_all_stores(
    tmp_path,
    monkeypatch,
    failing_stage
):
    root = tmp_path / "repository"
    root.mkdir()

    chunks = [
        {
            "name": "run",
            "file": "app.py",
            "start_line": 1,
            "end_line": 2,
            "type": "function",
            "content": "def run(): pass"
        }
    ]

    monkeypatch.setattr(
        indexing_service,
        "index_python_repository",
        lambda path: chunks
    )
    monkeypatch.setattr(
        indexing_service,
        "extract_repository_metadata",
        lambda path: {}
    )
    monkeypatch.setattr(
        indexing_service,
        "index_python_call_relationships",
        lambda path: []
    )
    monkeypatch.setattr(
        indexing_service,
        "classify_calls",
        lambda relationships, symbols, metadata: []
    )

    storage_stages = [
        "store_chunks",
        "store_keyword_chunks",
        "store_relationships",
        "store_symbols"
    ]

    for stage in storage_stages:
        monkeypatch.setattr(
            indexing_service,
            stage,
            lambda *args, **kwargs: 1
        )

    def fail(*args, **kwargs):
        raise RuntimeError(f"Failure at {failing_stage}")

    monkeypatch.setattr(
        indexing_service,
        failing_stage,
        fail
    )

    cleanup_calls = []

    cleanup_functions = [
        "clear_repository_chunks",
        "clear_repository_keyword_chunks",
        "clear_repository_relationships",
        "clear_repository_symbols"
    ]

    for function_name in cleanup_functions:
        monkeypatch.setattr(
            indexing_service,
            function_name,
            lambda repository_id, name=function_name:
                cleanup_calls.append(name)
        )

    with pytest.raises(
        RuntimeError,
        match=f"Failure at {failing_stage}"
    ):
        indexing_service.index_repository(
            "recovery_repo",
            root,
            object()
        )

    assert len(cleanup_calls) == 4
    assert set(cleanup_calls) == set(cleanup_functions)


def test_cleanup_continues_after_one_store_cleanup_fails(monkeypatch):
    cleanup_calls = []

    def failing_cleanup(repository_id):
        cleanup_calls.append("semantic")
        raise RuntimeError("Chroma unavailable")

    def successful_cleanup(name):
        def cleanup(repository_id):
            cleanup_calls.append(name)
        return cleanup

    monkeypatch.setattr(
        indexing_service,
        "clear_repository_chunks",
        failing_cleanup
    )
    monkeypatch.setattr(
        indexing_service,
        "clear_repository_keyword_chunks",
        successful_cleanup("keyword")
    )
    monkeypatch.setattr(
        indexing_service,
        "clear_repository_relationships",
        successful_cleanup("relationships")
    )
    monkeypatch.setattr(
        indexing_service,
        "clear_repository_symbols",
        successful_cleanup("symbols")
    )

    failures = indexing_service.clear_repository_index("recovery_repo")

    assert failures == ["semantic"]
    assert set(cleanup_calls) == {
        "semantic",
        "keyword",
        "relationships",
        "symbols"
    }

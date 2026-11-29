import io
import zipfile
from pathlib import Path

import pytest

from backend.services import (
    repository_service as repository,
    repository_registry as registry,
    indexing_service as indexing,
    qa_service as qa,
    structural_query as structural,
)


# =========================================================
# REPOSITORY EXTRACTION TESTS
# =========================================================

def make_zip(files):
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)

    buffer.seek(0)
    return buffer


def test_extract_repository_successfully(tmp_path):
    archive = make_zip({
        "app.py": "print('hello')",
        "src/helper.py": "def help(): pass"
    })

    zip_path = tmp_path / "repo.zip"
    zip_path.write_bytes(archive.getvalue())

    destination = tmp_path / "extracted"

    result = repository.extract_repository(
        str(zip_path),
        str(destination)
    )

    assert result["file_count"] == 2
    assert "app.py" in result["files"]
    assert "src/helper.py" in result["files"]
    assert (destination / "app.py").exists()


def test_extract_repository_ignores_unwanted_directories(tmp_path):
    archive = make_zip({
        "app.py": "print('hello')",
        ".git/config": "ignored",
        ".venv/lib/module.py": "ignored",
        "__pycache__/module.pyc": "ignored",
        "node_modules/package/index.js": "ignored",
        ".pytest_cache/data": "ignored"
    })

    zip_path = tmp_path / "repo.zip"
    zip_path.write_bytes(archive.getvalue())

    destination = tmp_path / "extracted"

    result = repository.extract_repository(
        str(zip_path),
        str(destination)
    )

    assert result["file_count"] == 1
    assert result["files"] == ["app.py"]


@pytest.mark.parametrize(
    "unsafe_name",
    [
        "../outside.py",
        "/outside.py",
        "safe/../../outside.py"
    ]
)
def test_extract_repository_rejects_unsafe_paths(
    tmp_path,
    unsafe_name
):
    archive = make_zip({unsafe_name: "malicious content"})

    zip_path = tmp_path / "unsafe.zip"
    zip_path.write_bytes(archive.getvalue())

    destination = tmp_path / "extracted"

    with pytest.raises(ValueError, match="Unsafe path"):
        repository.extract_repository(
            str(zip_path),
            str(destination)
        )

    assert not (tmp_path / "outside.py").exists()


def test_extract_repository_rejects_too_many_files(
    tmp_path,
    monkeypatch
):
    monkeypatch.setattr(repository, "MAX_FILES", 1)

    archive = make_zip({
        "one.py": "1",
        "two.py": "2"
    })

    zip_path = tmp_path / "many.zip"
    zip_path.write_bytes(archive.getvalue())

    with pytest.raises(ValueError, match="too many files"):
        repository.extract_repository(
            str(zip_path),
            str(tmp_path / "extracted")
        )


def test_extract_repository_rejects_large_uncompressed_size(
    tmp_path,
    monkeypatch
):
    monkeypatch.setattr(
        repository,
        "MAX_UNCOMPRESSED_SIZE",
        5
    )

    archive = make_zip({
        "large.py": "123456789"
    })

    zip_path = tmp_path / "large.zip"
    zip_path.write_bytes(archive.getvalue())

    with pytest.raises(ValueError, match="100 MB limit"):
        repository.extract_repository(
            str(zip_path),
            str(tmp_path / "extracted")
        )


def test_extract_repository_handles_empty_archive(tmp_path):
    archive = make_zip({})

    zip_path = tmp_path / "empty.zip"
    zip_path.write_bytes(archive.getvalue())

    result = repository.extract_repository(
        str(zip_path),
        str(tmp_path / "extracted")
    )

    assert result["file_count"] == 0
    assert result["files"] == []


def test_extract_repository_rejects_malformed_zip(tmp_path):
    zip_path = tmp_path / "bad.zip"
    zip_path.write_bytes(b"not a zip archive")

    with pytest.raises(zipfile.BadZipFile):
        repository.extract_repository(
            str(zip_path),
            str(tmp_path / "extracted")
        )


# =========================================================
# REPOSITORY REGISTRY TESTS
# =========================================================

@pytest.fixture
def isolated_registry(tmp_path, monkeypatch):
    database_path = tmp_path / "registry.db"

    monkeypatch.setattr(
        registry,
        "REPOSITORY_REGISTRY_PATH",
        database_path
    )

    registry.initialize_registry()
    return database_path


def test_registry_register_and_retrieve_repository(
    isolated_registry,
    tmp_path
):
    repository_path = tmp_path / "repo"
    repository_path.mkdir()

    registry.register_repository(
        "repo-1",
        repository_path
    )

    result = registry.get_repository("repo-1")

    assert result is not None
    assert result["repository_id"] == "repo-1"
    assert result["repository_path"] == str(repository_path)
    assert result["indexed"] is False
    assert result["index_stats"] is None
    assert result["created_at"]


def test_registry_returns_none_for_unknown_repository(
    isolated_registry
):
    assert registry.get_repository("missing") is None


def test_registry_marks_repository_indexed(
    isolated_registry,
    tmp_path
):
    repository_path = tmp_path / "repo"
    repository_path.mkdir()

    registry.register_repository("repo-2", repository_path)

    stats = {
        "chunks_indexed": 10,
        "symbols_indexed": 5
    }

    registry.mark_repository_indexed("repo-2", stats)

    result = registry.get_repository("repo-2")

    assert result["indexed"] is True
    assert result["index_stats"] == stats


def test_registry_lists_repositories(
    isolated_registry,
    tmp_path
):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()

    registry.register_repository("first", first)
    registry.register_repository("second", second)

    results = registry.list_repositories()
    ids = {item["repository_id"] for item in results}

    assert ids == {"first", "second"}


def test_registry_rejects_duplicate_repository_id(
    isolated_registry,
    tmp_path
):
    repository_path = tmp_path / "repo"
    repository_path.mkdir()

    registry.register_repository("duplicate", repository_path)

    with pytest.raises(Exception):
        registry.register_repository("duplicate", repository_path)


def test_registry_rejects_marking_unknown_repository_indexed(
    isolated_registry
):
    with pytest.raises(ValueError, match="not found"):
        registry.mark_repository_indexed(
            "missing",
            {"chunks_indexed": 1}
        )


# =========================================================
# INDEXING SERVICE TESTS
# =========================================================

def test_build_symbol_table_filters_non_symbols():
    chunks = [
        {
            "name": "MyClass",
            "file": "app.py",
            "start_line": 1,
            "end_line": 10,
            "type": "class"
        },
        {
            "name": "run",
            "file": "app.py",
            "start_line": 3,
            "end_line": 5,
            "type": "function"
        },
        {
            "name": "execute",
            "file": "app.py",
            "start_line": 4,
            "end_line": 5,
            "type": "method"
        },
        {
            "name": "module",
            "file": "app.py",
            "start_line": 1,
            "end_line": 12,
            "type": "module"
        }
    ]

    result = indexing.build_symbol_table(chunks)

    assert len(result) == 3
    assert {item["name"] for item in result} == {
        "MyClass", "run", "execute"
    }


def test_index_repository_rejects_missing_directory(
    tmp_path
):
    missing = tmp_path / "does-not-exist"

    with pytest.raises(ValueError, match="does not exist"):
        indexing.index_repository(
            "repo",
            str(missing),
            object()
        )


def test_index_repository_runs_indexing_pipeline(
    tmp_path,
    monkeypatch
):
    root = tmp_path / "repo"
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

    relationships = [
        {
            "file": "app.py",
            "caller": "run",
            "callee": "helper",
            "line": 2
        }
    ]

    classified = [
        {
            **relationships[0],
            "classification": "internal",
            "resolved_callee": "helper"
        }
    ]

    captured = {}

    monkeypatch.setattr(
        indexing,
        "index_python_repository",
        lambda path: chunks
    )
    monkeypatch.setattr(
        indexing,
        "extract_repository_metadata",
        lambda path: {}
    )
    monkeypatch.setattr(
        indexing,
        "store_chunks",
        lambda repo_id, data, model: len(data)
    )
    monkeypatch.setattr(
        indexing,
        "store_keyword_chunks",
        lambda repo_id, data: captured.update(
            keyword_chunks=len(data)
        )
    )
    monkeypatch.setattr(
        indexing,
        "index_python_call_relationships",
        lambda path: relationships
    )
    monkeypatch.setattr(
        indexing,
        "classify_calls",
        lambda rels, symbols, metadata: classified
    )
    monkeypatch.setattr(
        indexing,
        "store_relationships",
        lambda repo_id, data: captured.update(
            relationships=data
        )
    )
    monkeypatch.setattr(
        indexing,
        "store_symbols",
        lambda repo_id, data: captured.update(
            symbols=data
        )
    )

    result = indexing.index_repository(
        "repo-1",
        str(root),
        object()
    )

    assert result["repository_id"] == "repo-1"
    assert result["chunks_indexed"] == 1
    assert result["symbols_indexed"] == 1
    assert result["semantic_records"] == 1
    assert result["keyword_records"] == 1
    assert result["relationships_indexed"] == 1
    assert result["internal_calls"] == 1
    assert result["external_or_unresolved_calls"] == 0
    assert captured["keyword_chunks"] == 1
    assert len(captured["symbols"]) == 1


# =========================================================
# QA SERVICE TESTS
# =========================================================

class FakeLLM:
    def __init__(self, answer="Test answer"):
        self.answer = answer
        self.messages = None

    def generate(self, messages):
        self.messages = messages
        return self.answer


def test_qa_returns_fallback_when_no_chunks_found(monkeypatch):
    monkeypatch.setattr(
        qa,
        "hybrid_search",
        lambda **kwargs: []
    )

    class ShouldNotBeCalled:
        def generate(self, messages):
            raise AssertionError("LLM should not be called")

    result = qa.answer_repository_question(
        "repo",
        "What does this code do?",
        ShouldNotBeCalled(),
        object()
    )

    assert result["answer"] == (
        "I couldn't find relevant code in this repository."
    )
    assert result["sources"] == []


def test_qa_generates_answer_from_retrieved_chunks(monkeypatch):
    chunks = [
        {
            "file": "app.py",
            "name": "calculate",
            "type": "function",
            "content": "return a + b",
            "start_line": 1,
            "end_line": 2,
            "rrf_score": 0.9
        }
    ]

    monkeypatch.setattr(
        qa,
        "hybrid_search",
        lambda **kwargs: chunks
    )

    llm = FakeLLM("It adds two numbers.")

    result = qa.answer_repository_question(
        "repo",
        "What does calculate do?",
        llm,
        object()
    )

    assert result["answer"] == "It adds two numbers."
    assert len(result["sources"]) == 1
    assert result["sources"][0]["file"] == "app.py"
    assert result["sources"][0]["start_line"] == 1
    assert result["sources"][0]["name"] == "calculate"
    assert "return a + b" in llm.messages[1]["content"]


def test_qa_forwards_top_k_to_hybrid_search(monkeypatch):
    captured = {}

    def fake_search(**kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(qa, "hybrid_search", fake_search)

    qa.answer_repository_question(
        "repo-1",
        "Explain the code",
        FakeLLM(),
        object(),
        top_k=9
    )

    assert captured["repository_id"] == "repo-1"
    assert captured["question"] == "Explain the code"
    assert captured["top_k"] == 9


def test_qa_handles_missing_optional_line_metadata(monkeypatch):
    chunks = [
        {
            "file": "app.py",
            "name": "run",
            "type": "function",
            "content": "pass",
            "rrf_score": 0.5
        }
    ]

    monkeypatch.setattr(
        qa,
        "hybrid_search",
        lambda **kwargs: chunks
    )

    result = qa.answer_repository_question(
        "repo",
        "Explain run",
        FakeLLM(),
        object()
    )

    assert result["sources"][0]["start_line"] is None
    assert result["sources"][0]["end_line"] is None


def test_qa_propagates_llm_errors(monkeypatch):
    chunks = [
        {
            "file": "app.py",
            "name": "run",
            "type": "function",
            "content": "pass",
            "rrf_score": 0.5
        }
    ]

    monkeypatch.setattr(
        qa,
        "hybrid_search",
        lambda **kwargs: chunks
    )

    class BrokenLLM:
        def generate(self, messages):
            raise RuntimeError("LLM unavailable")

    with pytest.raises(RuntimeError, match="LLM unavailable"):
        qa.answer_repository_question(
            "repo",
            "Explain run",
            BrokenLLM(),
            object()
        )


# =========================================================
# STRUCTURAL QUERY TESTS
# =========================================================

def test_find_symbol_delegates_to_symbol_store(monkeypatch):
    monkeypatch.setattr(
        structural,
        "search_symbols",
        lambda repo, query: [{"name": "calculate"}]
    )

    result = structural.find_symbol("repo", "calc")

    assert result == [{"name": "calculate"}]


def test_find_symbol_exact_filters_partial_matches(monkeypatch):
    monkeypatch.setattr(
        structural,
        "search_symbols",
        lambda repo, query: [
            {"name": "run"},
            {"name": "runner"},
            {"name": "run_task"}
        ]
    )

    result = structural.find_symbol_exact("repo", "run")

    assert result == [{"name": "run"}]


def test_find_direct_callers_uses_resolved_callee(monkeypatch):
    relationships = [
        {
            "caller": "first",
            "callee": "alias",
            "resolved_callee": "target",
            "classification": "internal"
        },
        {
            "caller": "second",
            "callee": "target",
            "classification": "external_or_unresolved"
        },
        {
            "caller": "third",
            "callee": "target",
            "classification": "internal"
        }
    ]

    monkeypatch.setattr(
        structural,
        "get_relationships",
        lambda repo: relationships
    )

    result = structural.find_direct_callers("repo", "target")

    assert len(result) == 2
    assert {item["caller"] for item in result} == {
        "first", "third"
    }


def test_find_direct_callers_supports_legacy_relationships(
    monkeypatch
):
    relationships = [
        {
            "caller": "run",
            "callee": "target",
            "classification": "internal"
        }
    ]

    monkeypatch.setattr(
        structural,
        "get_relationships",
        lambda repo: relationships
    )

    result = structural.find_direct_callers("repo", "target")

    assert len(result) == 1
    assert result[0]["caller"] == "run"


def test_find_all_callers_delegates_to_trace_callers(monkeypatch):
    expected = [{"caller": "run", "depth": 1}]

    monkeypatch.setattr(
        structural,
        "get_relationships",
        lambda repo: []
    )
    monkeypatch.setattr(
        structural,
        "trace_callers",
        lambda relationships, name: expected
    )

    assert structural.find_all_callers("repo", "target") == expected


def test_trace_calls_delegates_to_trace_call_chain(monkeypatch):
    expected = [{"caller": "run", "callee": "helper"}]

    monkeypatch.setattr(
        structural,
        "get_relationships",
        lambda repo: []
    )
    monkeypatch.setattr(
        structural,
        "trace_call_chain",
        lambda relationships, name: expected
    )

    assert structural.trace_calls("repo", "run") == expected


def test_analyze_impact_uses_all_callers(monkeypatch):
    expected = [{"caller": "run", "depth": 1}]

    monkeypatch.setattr(
        structural,
        "find_all_callers",
        lambda repo, name: expected
    )

    assert structural.analyze_impact("repo", "target") == expected


def test_format_impact_report_when_no_callers(monkeypatch):
    monkeypatch.setattr(
        structural,
        "analyze_impact",
        lambda repo, name: []
    )

    result = structural.format_impact_report("repo", "unused")

    assert "No internal callers found" in result
    assert "unused" in result


def test_format_impact_report_includes_caller_details(monkeypatch):
    callers = [
        {
            "caller": "run",
            "resolved_callee": "calculate",
            "file": "app.py",
            "line": 10,
            "depth": 1
        }
    ]

    monkeypatch.setattr(
        structural,
        "analyze_impact",
        lambda repo, name: callers
    )

    result = structural.format_impact_report("repo", "calculate")

    assert "Impact analysis for: calculate" in result
    assert "Total caller relationships: 1" in result
    assert "run" in result
    assert "calculate" in result
    assert "app.py:10" in result

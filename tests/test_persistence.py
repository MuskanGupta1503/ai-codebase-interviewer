from backend.services import symbol_store, relationship_store


def test_symbol_storage_and_retrieval(tmp_path, monkeypatch):
    monkeypatch.setattr(
        symbol_store,
        "DB_PATH",
        str(tmp_path / "symbols.db")
    )

    symbols = [
        {
            "name": "UserService",
            "file": "service.py",
            "start_line": 4,
            "end_line": 9,
            "type": "class"
        },
        {
            "name": "UserService.fetch",
            "file": "service.py",
            "start_line": 5,
            "end_line": 6,
            "type": "method"
        }
    ]

    symbol_store.store_symbols("repo_a", symbols)

    results = symbol_store.search_symbols("repo_a", "UserService")

    assert len(results) == 2
    assert results[0]["name"] == "UserService"


def test_symbol_replacement_does_not_create_duplicates(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        symbol_store,
        "DB_PATH",
        str(tmp_path / "symbols.db")
    )

    original = [{
        "name": "old_function",
        "file": "old.py",
        "start_line": 1,
        "end_line": 3,
        "type": "function"
    }]

    updated = [{
        "name": "new_function",
        "file": "new.py",
        "start_line": 1,
        "end_line": 5,
        "type": "function"
    }]

    symbol_store.store_symbols("repo_a", original)
    symbol_store.store_symbols("repo_a", updated)

    results = symbol_store.search_symbols("repo_a", "")

    assert len(results) == 1
    assert results[0]["name"] == "new_function"


def test_symbol_repository_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(
        symbol_store,
        "DB_PATH",
        str(tmp_path / "symbols.db")
    )

    symbol = [{
        "name": "shared_name",
        "file": "main.py",
        "start_line": 1,
        "end_line": 2,
        "type": "function"
    }]

    symbol_store.store_symbols("repo_a", symbol)

    assert symbol_store.search_symbols("repo_a", "shared_name")
    assert symbol_store.search_symbols("repo_b", "shared_name") == []


def test_relationship_storage_preserves_resolution(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        relationship_store,
        "DB_PATH",
        str(tmp_path / "relationships.db")
    )

    relationships = [{
        "file": "service.py",
        "caller": "UserService.process",
        "callee": "self.fetch",
        "line": 9,
        "classification": "internal",
        "resolved_callee": "UserService.fetch"
    }]

    relationship_store.store_relationships("repo_a", relationships)

    results = relationship_store.get_relationships("repo_a")

    assert len(results) == 1
    assert results[0]["callee"] == "self.fetch"
    assert results[0]["resolved_callee"] == "UserService.fetch"


def test_relationship_replacement(tmp_path, monkeypatch):
    monkeypatch.setattr(
        relationship_store,
        "DB_PATH",
        str(tmp_path / "relationships.db")
    )

    original = [{
        "file": "main.py",
        "caller": "main",
        "callee": "old_function",
        "line": 1,
        "classification": "internal",
        "resolved_callee": "old_function"
    }]

    updated = [{
        "file": "main.py",
        "caller": "main",
        "callee": "new_function",
        "line": 2,
        "classification": "internal",
        "resolved_callee": "new_function"
    }]

    relationship_store.store_relationships("repo_a", original)
    relationship_store.store_relationships("repo_a", updated)

    results = relationship_store.get_relationships("repo_a")

    assert len(results) == 1
    assert results[0]["resolved_callee"] == "new_function"


def test_relationship_repository_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(
        relationship_store,
        "DB_PATH",
        str(tmp_path / "relationships.db")
    )

    relationship = [{
        "file": "main.py",
        "caller": "main",
        "callee": "fetch",
        "line": 1,
        "classification": "internal",
        "resolved_callee": "fetch"
    }]

    relationship_store.store_relationships("repo_a", relationship)

    assert len(relationship_store.get_relationships("repo_a")) == 1
    assert relationship_store.get_relationships("repo_b") == []

from backend.services import structural_query


SYMBOLS = [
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


RELATIONSHIPS = [
    {
        "file": "service.py",
        "caller": "UserService.fetch",
        "callee": "get_user",
        "resolved_callee": "get_user",
        "line": 6,
        "classification": "internal"
    },
    {
        "file": "service.py",
        "caller": "UserService.process",
        "callee": "self.fetch",
        "resolved_callee": "UserService.fetch",
        "line": 9,
        "classification": "internal"
    },
    {
        "file": "main.py",
        "caller": "<module>",
        "callee": "service.process",
        "resolved_callee": "UserService.process",
        "line": 5,
        "classification": "internal"
    }
]


def setup_mocks(monkeypatch):
    monkeypatch.setattr(
        structural_query,
        "search_symbols",
        lambda repo, query: [
            symbol for symbol in SYMBOLS
            if query.lower() in symbol["name"].lower()
        ]
    )

    monkeypatch.setattr(
        structural_query,
        "get_relationships",
        lambda repo: RELATIONSHIPS
    )


def test_exact_symbol_lookup(monkeypatch):
    setup_mocks(monkeypatch)

    results = structural_query.find_symbol_exact(
        "repo", "UserService"
    )

    assert len(results) == 1
    assert results[0]["type"] == "class"


def test_partial_symbol_lookup(monkeypatch):
    setup_mocks(monkeypatch)

    results = structural_query.find_symbol("repo", "UserService")

    assert len(results) == 2


def test_direct_callers(monkeypatch):
    setup_mocks(monkeypatch)

    results = structural_query.find_direct_callers(
        "repo", "UserService.fetch"
    )

    assert len(results) == 1
    assert results[0]["caller"] == "UserService.process"


def test_transitive_callers(monkeypatch):
    setup_mocks(monkeypatch)

    results = structural_query.find_all_callers(
        "repo", "get_user"
    )

    assert len(results) == 3

    callers = {item["caller"] for item in results}

    assert callers == {
        "UserService.fetch",
        "UserService.process",
        "<module>"
    }


def test_outgoing_call_trace(monkeypatch):
    setup_mocks(monkeypatch)

    results = structural_query.trace_calls(
        "repo", "UserService.process"
    )

    assert len(results) == 2

    assert results[0]["resolved_callee"] == "UserService.fetch"
    assert results[0]["depth"] == 0

    assert results[1]["resolved_callee"] == "get_user"
    assert results[1]["depth"] == 1


def test_impact_analysis(monkeypatch):
    setup_mocks(monkeypatch)

    results = structural_query.analyze_impact(
        "repo", "get_user"
    )

    assert len(results) == 3
    assert results[0]["depth"] == 0
    assert results[1]["depth"] == 1
    assert results[2]["depth"] == 2


def test_impact_report_contains_source_locations(monkeypatch):
    setup_mocks(monkeypatch)

    report = structural_query.format_impact_report(
        "repo", "get_user"
    )

    assert "Impact analysis for: get_user" in report
    assert "service.py:6" in report
    assert "main.py:5" in report


def test_impact_report_when_no_callers(monkeypatch):
    monkeypatch.setattr(
        structural_query,
        "get_relationships",
        lambda repo: []
    )

    report = structural_query.format_impact_report(
        "repo", "unused_function"
    )

    assert "No internal callers found" in report

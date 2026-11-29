from backend.services.code_relationships import (
    classify_calls,
    trace_call_chain,
    trace_callers
)


def test_classify_internal_and_external_calls():
    symbols = [
        {"name": "fetch_user"},
        {"name": "UserService.fetch"}
    ]

    relationships = [
        {
            "caller": "UserService.fetch",
            "callee": "fetch_user",
            "file": "service.py",
            "line": 5
        },
        {
            "caller": "fetch_user",
            "callee": "requests.get",
            "file": "api.py",
            "line": 8
        }
    ]

    result = classify_calls(relationships, symbols)

    assert result[0]["classification"] == "internal"
    assert result[0]["resolved_callee"] == "fetch_user"

    assert result[1]["classification"] == "external_or_unresolved"


def test_resolve_self_method_call():
    symbols = [
        {"name": "UserService.process"},
        {"name": "UserService.fetch"}
    ]

    relationships = [
        {
            "caller": "UserService.process",
            "callee": "self.fetch",
            "file": "service.py",
            "line": 10
        }
    ]

    result = classify_calls(relationships, symbols)

    assert result[0]["classification"] == "internal"
    assert result[0]["resolved_callee"] == "UserService.fetch"


def test_forward_call_trace():
    relationships = [
        {
            "caller": "main",
            "callee": "process",
            "resolved_callee": "process",
            "classification": "internal"
        },
        {
            "caller": "process",
            "callee": "fetch",
            "resolved_callee": "fetch",
            "classification": "internal"
        }
    ]

    result = trace_call_chain(relationships, "main")

    assert len(result) == 2
    assert result[0]["depth"] == 0
    assert result[1]["depth"] == 1


def test_reverse_call_trace():
    relationships = [
        {
            "caller": "process",
            "callee": "fetch",
            "resolved_callee": "fetch",
            "classification": "internal"
        },
        {
            "caller": "main",
            "callee": "process",
            "resolved_callee": "process",
            "classification": "internal"
        }
    ]

    result = trace_callers(relationships, "fetch")

    assert len(result) == 2
    assert result[0]["caller"] == "process"
    assert result[1]["caller"] == "main"


def test_forward_trace_handles_cycles():
    relationships = [
        {
            "caller": "function_a",
            "callee": "function_b",
            "resolved_callee": "function_b",
            "classification": "internal"
        },
        {
            "caller": "function_b",
            "callee": "function_a",
            "resolved_callee": "function_a",
            "classification": "internal"
        }
    ]

    result = trace_call_chain(relationships, "function_a")

    assert len(result) == 2


def test_reverse_trace_handles_cycles():
    relationships = [
        {
            "caller": "function_a",
            "callee": "function_b",
            "resolved_callee": "function_b",
            "classification": "internal"
        },
        {
            "caller": "function_b",
            "callee": "function_a",
            "resolved_callee": "function_a",
            "classification": "internal"
        }
    ]

    result = trace_callers(relationships, "function_a")

    assert len(result) == 2

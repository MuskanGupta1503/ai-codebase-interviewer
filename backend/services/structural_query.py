from backend.services.symbol_store import search_symbols
from backend.services.relationship_store import get_relationships
from backend.services.code_relationships import (
    trace_call_chain,
    trace_callers
)


def find_symbol(repository_id, query):
    """Find symbols using partial name matching."""
    return search_symbols(repository_id, query)


def find_symbol_exact(repository_id, symbol_name):
    """Find symbols whose names match exactly."""
    return [
        symbol
        for symbol in search_symbols(repository_id, symbol_name)
        if symbol["name"] == symbol_name
    ]


def find_direct_callers(repository_id, symbol_name):
    """Find functions that directly call the given symbol."""
    relationships = get_relationships(repository_id)

    return [
        relationship
        for relationship in relationships
        if relationship["classification"] == "internal"
        and relationship.get("resolved_callee", relationship["callee"])
        == symbol_name
    ]


def find_callers(repository_id, symbol_name):
    """Backward-compatible alias for direct caller lookup."""
    return find_direct_callers(repository_id, symbol_name)


def find_all_callers(repository_id, symbol_name):
    """Find direct and transitive callers."""
    relationships = get_relationships(repository_id)
    return trace_callers(relationships, symbol_name)


def trace_calls(repository_id, function_name):
    """Trace outgoing calls from a function."""
    relationships = get_relationships(repository_id)
    return trace_call_chain(relationships, function_name)


def analyze_impact(repository_id, symbol_name):
    """Find direct and transitive callers potentially affected by a change."""
    return find_all_callers(repository_id, symbol_name)


def format_impact_report(repository_id, symbol_name):
    """Generate a readable impact report."""
    callers = analyze_impact(repository_id, symbol_name)

    if not callers:
        return (
            f"No internal callers found for '{symbol_name}'. "
            "This does not prove the symbol has no runtime dependencies."
        )

    lines = [
        f"Impact analysis for: {symbol_name}",
        f"Total caller relationships: {len(callers)}",
        ""
    ]

    for caller in callers:
        lines.append(
            f"Depth {caller['depth']}: "
            f"{caller['caller']} calls {caller['resolved_callee']} "
            f"({caller['file']}:{caller['line']})"
        )

    return "\\n".join(lines)

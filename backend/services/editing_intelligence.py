
from collections import deque

from backend.services.relationship_store import get_relationships
from backend.services.symbol_store import search_symbols


def analyze_edit_impact(
    repository_id: str,
    target_symbols: list,
    target_files: list = None,
    max_depth: int = 3,
    max_results: int = 50
) -> dict:
    """
    Identify files potentially affected by changing repository symbols.

    Uses indexed internal call relationships. Ambiguous symbol resolutions
    are reported separately rather than treated as confirmed dependencies.
    Does not modify repository files.
    """

    if not target_symbols and not target_files:
        raise ValueError("At least one target symbol or file is required.")

    if max_depth < 0 or max_results < 1:
        raise ValueError("Invalid impact analysis limits.")

    relationships = get_relationships(repository_id)

    symbol_cache = {}

    def find_symbols(name):
        if name not in symbol_cache:
            matches = search_symbols(repository_id, name)
            symbol_cache[name] = [
                item for item in matches
                if item.get("name") == name
            ]
        return symbol_cache[name]

    queue = deque()
    visited = set()
    affected_files = set(target_files or [])
    confirmed_relationships = []
    ambiguous_relationships = []
    unresolved_callers = []

    # Resolve starting symbols.
    for item in target_symbols:
        if isinstance(item, str):
            name = item
            preferred_file = None
        elif isinstance(item, dict):
            name = item.get("name")
            preferred_file = item.get("file")
        else:
            raise ValueError("Invalid target symbol.")

        if not isinstance(name, str) or not name:
            raise ValueError("Target symbol needs a valid name.")

        matches = find_symbols(name)

        if preferred_file:
            matches = [
                symbol for symbol in matches
                if symbol.get("file") == preferred_file
            ]

        if len(matches) != 1:
            ambiguous_relationships.append({
                "type": "target_symbol",
                "symbol": name,
                "file": preferred_file,
                "reason": (
                    "Symbol not found."
                    if not matches
                    else "Multiple matching symbol definitions."
                )
            })
            continue

        symbol = matches[0]
        identity = (symbol["file"], symbol["name"])

        if identity not in visited:
            visited.add(identity)
            queue.append((symbol, 0))
            affected_files.add(symbol["file"])

    # Trace incoming internal calls.
    while queue and len(confirmed_relationships) < max_results:
        current, depth = queue.popleft()

        if depth >= max_depth:
            continue

        incoming = [
            relation for relation in relationships
            if relation.get("classification") == "internal"
            and relation.get(
                "resolved_callee", relation.get("callee")
            ) == current["name"]
        ]

        callee_matches = find_symbols(current["name"])

        # The relationship index stores resolved names, not resolved
        # definition files. Duplicate definitions cannot be attributed safely.
        if len(callee_matches) != 1:
            for relation in incoming:
                ambiguous_relationships.append({
                    "type": "caller_relationship",
                    "symbol": current["name"],
                    "file": relation.get("file"),
                    "caller": relation.get("caller"),
                    "line": relation.get("line"),
                    "reason": "Callee name has multiple definitions."
                })
            continue

        for relation in incoming:
            if len(confirmed_relationships) >= max_results:
                break

            caller_name = relation.get("caller")
            caller_file = relation.get("file")

            evidence = {
                "symbol": current["name"],
                "symbol_file": current["file"],
                "caller": caller_name,
                "caller_file": caller_file,
                "line": relation.get("line"),
                "depth": depth + 1
            }

            # Module-level calls do not have a function symbol to traverse.
            if not caller_name or caller_name == "<module>":
                unresolved_callers.append({
                    **evidence,
                    "reason": "Module-level caller; no function symbol."
                })
                if caller_file:
                    affected_files.add(caller_file)
                continue

            caller_matches = [
                symbol for symbol in find_symbols(caller_name)
                if symbol.get("file") == caller_file
            ]

            if len(caller_matches) != 1:
                unresolved_callers.append({
                    **evidence,
                    "reason": (
                        "Caller definition could not be resolved uniquely."
                    )
                })
                if caller_file:
                    affected_files.add(caller_file)
                continue

            confirmed_relationships.append(evidence)

            if caller_file:
                affected_files.add(caller_file)

            caller_symbol = caller_matches[0]
            identity = (
                caller_symbol["file"],
                caller_symbol["name"]
            )

            if identity not in visited:
                visited.add(identity)
                queue.append((caller_symbol, depth + 1))

    return {
        "status": "impact_analyzed",
        "target_symbols": target_symbols,
        "affected_files": sorted(affected_files),
        "confirmed_relationships": confirmed_relationships,
        "ambiguous_relationships": ambiguous_relationships,
        "unresolved_callers": unresolved_callers,
        "analysis_limits": {
            "max_depth": max_depth,
            "max_results": max_results
        }
    }

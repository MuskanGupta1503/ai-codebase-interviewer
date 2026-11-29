def classify_calls(relationships, symbols, repository_metadata=None):
    """Classify calls using symbols, imports and basic instance type information."""

    repository_metadata = repository_metadata or {}

    symbol_lookup = {}

    for symbol in symbols:
        symbol_lookup.setdefault(symbol["name"], []).append(symbol)

    def resolve_import(file, name):
        file_metadata = repository_metadata.get(file, {})
        imported_path = file_metadata.get("imports", {}).get(name)

        if not imported_path:
            return None

        return imported_path.split(".")[-1]

    def resolve_instance_type(file, variable):
        file_metadata = repository_metadata.get(file, {})
        return file_metadata.get("variable_types", {}).get(variable)

    classified = []

    for relationship in relationships:
        caller = relationship["caller"]
        callee = relationship["callee"]
        file = relationship["file"]

        resolved_name = None

        if callee.startswith("self."):
            owner = caller.rsplit(".", 1)[0] if "." in caller else None
            if owner:
                resolved_name = f"{owner}.{callee.split('.', 1)[1]}"

        elif "." in callee:
            variable, method = callee.split(".", 1)
            class_name = resolve_instance_type(file, variable)

            if class_name:
                resolved_name = f"{class_name}.{method}"

        else:
            resolved_name = callee

        if resolved_name and resolved_name not in symbol_lookup:
            imported_name = resolve_import(file, resolved_name)

            if imported_name:
                resolved_name = imported_name

        if resolved_name in symbol_lookup:
            classification = "internal"
        else:
            classification = "external_or_unresolved"

        classified.append({
            **relationship,
            "classification": classification,
            "resolved_callee": resolved_name
        })

    return classified


def trace_call_chain(classified_relationships, start_function):
    results = []
    visited = set()

    def trace(function_name, depth):
        if function_name in visited:
            return

        visited.add(function_name)

        outgoing = [
            call for call in classified_relationships
            if call["caller"] == function_name
        ]

        for call in outgoing:
            results.append({**call, "depth": depth})

            if call["classification"] == "internal":
                trace(call.get("resolved_callee", call["callee"]), depth + 1)

    trace(start_function, 0)
    return results


def trace_callers(classified_relationships, target_function):
    results = []
    visited = set()

    def trace(function_name, depth):
        if function_name in visited:
            return

        visited.add(function_name)

        incoming = [
            call for call in classified_relationships
            if call.get("resolved_callee", call["callee"]) == function_name
            and call["classification"] == "internal"
        ]

        for call in incoming:
            results.append({**call, "depth": depth})
            trace(call["caller"], depth + 1)

    trace(target_function, 0)
    return results

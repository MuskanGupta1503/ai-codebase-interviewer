from pathlib import Path


def module_name_from_file(relative_file):
    path = Path(relative_file).with_suffix("")
    parts = list(path.parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def build_reexport_map(references):
    reexports = {}

    for reference in references:
        if reference.get("kind") != "from_import":
            continue

        source_file = reference.get("file", "")
        if Path(source_file).name != "__init__.py":
            continue

        package = module_name_from_file(source_file)
        imported_from = reference.get("imported_from")
        symbol = reference.get("symbol")

        if package and imported_from and symbol:
            reexports[f"{package}.{symbol}"] = (
                f"{imported_from}.{symbol}"
            )

    return reexports


def resolve_reexport_path(imported_path, reexports, max_depth=20):
    current = imported_path
    visited = set()

    for _ in range(max_depth):
        if current in visited:
            break
        visited.add(current)

        next_path = reexports.get(current)
        if not next_path:
            break
        current = next_path

    return current


def classify_symbol_references(
    repository_path,
    target_symbols,
    analysis_result,
    repository_metadata
):
    targets = []

    for item in target_symbols:
        if isinstance(item, str):
            name, target_file = item, None
        else:
            name = item["name"]
            target_file = item.get("file")

        targets.append({
            "name": name,
            "file": target_file,
            "module": module_name_from_file(target_file)
            if target_file else None
        })

    references = analysis_result.get("references", [])
    reexports = build_reexport_map(references)
    classified = []

    for reference in references:
        result = dict(reference)
        result["classification"] = "ambiguous"
        result["resolution_reason"] = "Name match only"

        metadata = repository_metadata.get(result["file"], {})
        imports = metadata.get("imports", {})

        symbol = result["symbol"]
        kind = result["kind"]
        imported_from = result.get("imported_from")
        qualifier = result.get("qualifier")

        for target in targets:
            target_name = target["name"]
            target_module = target["module"]

            if not target_module:
                continue

            expected_path = f"{target_module}.{target_name}"

            if (
                kind == "from_import"
                and symbol == target_name
                and imported_from
                and f"{imported_from}.{symbol}" == expected_path
            ):
                result["classification"] = "confirmed"
                result["resolution_reason"] = "Import path matches target"
                break

            imported_path = None

            if kind in {"function_call", "name_reference"}:
                # The analyzer stores the complete imported path for
                # subsequent usage of an imported symbol.
                imported_path = imported_from or imports.get(symbol)

            elif kind in {"from_import", "import_alias"}:
                # Import declarations store the module, not the full path.
                if imported_from:
                    imported_path = f"{imported_from}.{symbol}"
                else:
                    imported_path = imports.get(symbol)

            if imported_path:
                resolved_path = resolve_reexport_path(
                    imported_path, reexports
                )

                if resolved_path == expected_path:
                    result["classification"] = "confirmed"
                    result["resolution_reason"] = (
                        "Import resolves through package re-export"
                        if resolved_path != imported_path
                        else "Local alias resolves to target symbol"
                    )
                    break

            if qualifier and kind in {
                "method_or_attribute_call", "attribute_reference"
            }:
                imported_module = imports.get(qualifier)

                if (
                    imported_module == target_module
                    and symbol == target_name
                ):
                    result["classification"] = "confirmed"
                    result["resolution_reason"] = (
                        "Imported qualifier resolves to target module"
                    )
                    break

        classified.append(result)

    counts = {
        "confirmed": 0,
        "ambiguous": 0,
        "unresolved": 0
    }

    for item in classified:
        counts[item["classification"]] += 1

    return {
        **analysis_result,
        "references": classified,
        "classification_counts": counts,
        "reexport_count": len(reexports)
    }

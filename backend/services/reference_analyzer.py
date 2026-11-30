import ast
from pathlib import Path


def resolve_import_module(relative_file, module, level):
    """Resolve a Python import into a repository-relative module path."""
    if level == 0:
        return module or ""

    parent = list(Path(relative_file).parent.parts)

    # level=1 means current package; level=2 means its parent.
    remove_count = level - 1

    if remove_count > len(parent):
        return None

    if remove_count:
        parent = parent[:-remove_count]

    parts = parent + (module.split(".") if module else [])

    return ".".join(part for part in parts if part)


IGNORED_DIRS = {
    ".git", ".venv", "venv", "__pycache__",
    "node_modules", ".idea", ".pytest_cache"
}


def analyze_symbol_references(
    repository_path: str,
    target_symbols: list,
    max_files: int = 5000,
    max_references: int = 500
) -> dict:
    """
    Find imports, calls and direct name references to target symbols.

    This is read-only. Results are evidence, not proof that every
    reference must change.
    """

    root = Path(repository_path).resolve()

    if not root.is_dir():
        raise ValueError("Repository directory does not exist.")

    if not target_symbols:
        raise ValueError("At least one target symbol is required.")

    if max_files < 1 or max_references < 1:
        raise ValueError("Analysis limits must be positive.")

    targets = {}

    for item in target_symbols:
        if isinstance(item, str):
            name = item
            target_file = None
        elif isinstance(item, dict):
            name = item.get("name")
            target_file = item.get("file")
        else:
            raise ValueError("Invalid target symbol.")

        if not isinstance(name, str) or not name.isidentifier():
            raise ValueError("Target symbol must be a valid identifier.")

        targets.setdefault(name, set()).add(target_file)

    references = []
    parse_errors = []
    files_scanned = 0
    truncated = False

    for file_path in root.rglob("*.py"):
        if any(part in IGNORED_DIRS for part in file_path.relative_to(root).parts):
            continue

        if files_scanned >= max_files:
            truncated = True
            break

        try:
            resolved = file_path.resolve()
            resolved.relative_to(root)
            if file_path.is_symlink() or not resolved.is_file():
                continue

            if resolved.stat().st_size > 1024 * 1024:
                continue

            source = resolved.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(file_path))
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
            parse_errors.append(str(file_path.relative_to(root)))
            continue

        files_scanned += 1
        relative = str(file_path.relative_to(root))

        class ReferenceVisitor(ast.NodeVisitor):
            def __init__(self):
                self.imported_aliases = {}

                for candidate in ast.walk(tree):
                    if isinstance(candidate, ast.ImportFrom):
                        for alias in candidate.names:
                            if alias.name == "*":
                                continue

                            local_name = alias.asname or alias.name
                            resolved_module = resolve_import_module(
                                relative,
                                candidate.module,
                                candidate.level
                            )

                            if resolved_module is not None:
                                self.imported_aliases[local_name] = (
                                    f"{resolved_module}.{alias.name}"
                                )

            def add(self, name, kind, node, imported_from=None, qualifier=None):
                is_target = name in targets
                is_target_alias = (
                    kind in {"function_call", "name_reference"}
                    and name in self.imported_aliases
                    and any(
                        self.imported_aliases[name]
                        == (
                            Path(target_file).with_suffix("").as_posix().replace("/", ".")
                            + "." + target_name
                        )
                        for target_name, target_files in targets.items()
                        for target_file in target_files
                        if target_file
                    )
                )

                if not is_target and not is_target_alias:
                    return

                if len(references) >= max_references:
                    return

                references.append({
                    "symbol": name,
                    "kind": kind,
                    "file": relative,
                    "line": getattr(node, "lineno", None),
                    "imported_from": (
                        imported_from or self.imported_aliases.get(name)
                    ),
                    "qualifier": qualifier
                })

            def visit_Import(self, node):
                for alias in node.names:
                    bound_name = alias.asname or alias.name.split(".")[0]
                    self.add(
                        bound_name, "import",
                        node, alias.name
                    )

            def visit_ImportFrom(self, node):
                module = resolve_import_module(
                    relative,
                    node.module,
                    node.level
                )

                for alias in node.names:
                    if alias.name == "*":
                        continue

                    if module is None:
                        continue

                    bound_name = alias.asname or alias.name

                    self.add(
                        alias.name, "from_import",
                        node, module
                    )

                    if alias.asname:
                        self.add(
                            bound_name, "import_alias",
                            node, module
                        )

            def visit_Call(self, node):
                function = node.func

                if isinstance(function, ast.Name):
                    self.add(function.id, "function_call", node)

                elif isinstance(function, ast.Attribute):
                    self.add(
                        function.attr,
                        "method_or_attribute_call",
                        node,
                        qualifier=ast.unparse(function.value)
                    )

                self.generic_visit(node)

            def visit_Name(self, node):
                if isinstance(node.ctx, ast.Load):
                    self.add(node.id, "name_reference", node)
                self.generic_visit(node)

            def visit_Attribute(self, node):
                self.add(
                    node.attr,
                    "attribute_reference",
                    node,
                    qualifier=ast.unparse(node.value)
                )
                self.generic_visit(node)

        ReferenceVisitor().visit(tree)

        if len(references) >= max_references:
            truncated = True
            break

    # Remove duplicate observations at the same source location.
    unique = {}
    for item in references:
        key = (
            item["symbol"], item["kind"],
            item["file"], item["line"],
            item["imported_from"]
        )
        unique[key] = item

    results = list(unique.values())

    return {
        "status": "reference_analysis_complete",
        "references": results,
        "files_scanned": files_scanned,
        "reference_count": len(results),
        "parse_errors": parse_errors,
        "truncated": truncated,
        "limits": {
            "max_files": max_files,
            "max_references": max_references
        }
    }

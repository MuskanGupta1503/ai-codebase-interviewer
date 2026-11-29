from pathlib import Path
import ast


def extract_repository_metadata(repository_path):
    """Extract imports, classes and basic variable-to-class associations."""

    root = Path(repository_path)
    metadata = {}

    for file_path in root.rglob("*.py"):
        if any(
            part in {".git", ".venv", "venv", "node_modules", "__pycache__"}
            for part in file_path.parts
        ):
            continue

        relative_file = file_path.relative_to(root).as_posix()

        tree = ast.parse(file_path.read_text(encoding="utf-8"))

        imports = {}
        classes = set()
        variable_types = {}

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports[alias.asname or alias.name.split(".")[0]] = alias.name

            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    imports[alias.asname or alias.name] = (
                        f"{node.module}.{alias.name}"
                        if node.module else alias.name
                    )

            elif isinstance(node, ast.ClassDef):
                classes.add(node.name)

            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                value = node.value

                if isinstance(value, ast.Call) and isinstance(value.func, ast.Name):
                    targets = (
                        node.targets
                        if isinstance(node, ast.Assign)
                        else [node.target]
                    )

                    for target in targets:
                        if isinstance(target, ast.Name):
                            variable_types[target.id] = value.func.id

        metadata[relative_file] = {
            "imports": imports,
            "classes": sorted(classes),
            "variable_types": variable_types
        }

    return metadata

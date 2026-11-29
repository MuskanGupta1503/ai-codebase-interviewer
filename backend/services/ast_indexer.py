
import ast
from pathlib import Path


def extract_python_chunks(file_path: Path, repository_root: Path) -> list:
    """Extract non-overlapping functions, classes and module-level code."""

    try:
        source = file_path.read_text(
            encoding="utf-8",
            errors="ignore"
        )
        tree = ast.parse(source)
    except (SyntaxError, OSError, ValueError):
        return []

    lines = source.splitlines()
    chunks = []

    def get_start(node):
        decorators = getattr(node, "decorator_list", [])
        if decorators:
            return min(node.lineno, *(d.lineno for d in decorators))
        return node.lineno

    def add_chunk(start, end, chunk_type, name):
        content = "\n".join(lines[start - 1:end])

        chunks.append({
            "file": str(file_path.relative_to(repository_root)),
            "start_line": start,
            "end_line": end,
            "content": content,
            "type": chunk_type,
            "name": name
        })

    module_nodes = []

    def flush_module_nodes():
        if not module_nodes:
            return

        start = min(get_start(node) for node in module_nodes)
        end = max(
            getattr(node, "end_lineno", node.lineno)
            for node in module_nodes
        )

        name = f"{file_path.stem}_module_{start}"

        add_chunk(start, end, "module", name)
        module_nodes.clear()

    for node in tree.body:

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            flush_module_nodes()

            add_chunk(
                get_start(node),
                getattr(node, "end_lineno", node.lineno),
                "function",
                node.name
            )

        elif isinstance(node, ast.ClassDef):
            flush_module_nodes()

            add_chunk(
                get_start(node),
                getattr(node, "end_lineno", node.lineno),
                "class",
                node.name
            )

            for child in node.body:
                if isinstance(
                    child,
                    (ast.FunctionDef, ast.AsyncFunctionDef)
                ):
                    add_chunk(
                        get_start(child),
                        getattr(child, "end_lineno", child.lineno),
                        "method",
                        f"{node.name}.{child.name}"
                    )

        else:
            module_nodes.append(node)

    flush_module_nodes()

    return sorted(
        chunks,
        key=lambda chunk: chunk["start_line"]
    )


def index_python_repository(repository_path: str) -> list:
    root = Path(repository_path)
    chunks = []

    ignored_dirs = {
        ".git", ".venv", "venv",
        "node_modules", "__pycache__"
    }

    for file_path in root.rglob("*.py"):
        if any(part in ignored_dirs for part in file_path.parts):
            continue

        chunks.extend(
            extract_python_chunks(file_path, root)
        )

    return chunks


def extract_python_calls(
    file_path: Path,
    repository_root: Path
) -> list:
    """Extract function and method call relationships from Python code."""

    try:
        source = file_path.read_text(
            encoding="utf-8",
            errors="ignore"
        )
        tree = ast.parse(source)

    except (SyntaxError, OSError, ValueError):
        return []

    calls = []

    class CallVisitor(ast.NodeVisitor):

        def __init__(self):
            self.scope_stack = []
            self.class_stack = []

        def visit_ClassDef(self, node):
            self.class_stack.append(node.name)

            for child in node.body:
                self.visit(child)

            self.class_stack.pop()

        def visit_FunctionDef(self, node):
            self._visit_function(node)

        def visit_AsyncFunctionDef(self, node):
            self._visit_function(node)

        def _visit_function(self, node):
            if self.class_stack:
                caller = (
                    ".".join(self.class_stack)
                    + "."
                    + node.name
                )
            else:
                caller = node.name

            self.scope_stack.append(caller)

            for child in node.body:
                self.visit(child)

            self.scope_stack.pop()

        def visit_Call(self, node):
            if isinstance(node.func, ast.Name):
                callee = node.func.id

            elif isinstance(node.func, ast.Attribute):
                try:
                    callee = ast.unparse(node.func)
                except Exception:
                    callee = node.func.attr

            else:
                callee = None

            if callee:
                caller = (
                    self.scope_stack[-1]
                    if self.scope_stack
                    else "<module>"
                )

                calls.append({
                    "file": str(
                        file_path.relative_to(repository_root)
                    ),
                    "caller": caller,
                    "callee": callee,
                    "line": node.lineno
                })

            self.generic_visit(node)

    CallVisitor().visit(tree)

    return calls


def index_python_call_relationships(
    repository_path: str
) -> list:
    """Extract call relationships from every Python file."""

    root = Path(repository_path)
    relationships = []

    ignored_dirs = {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__"
    }

    for file_path in root.rglob("*.py"):

        if any(part in ignored_dirs for part in file_path.parts):
            continue

        relationships.extend(
            extract_python_calls(file_path, root)
        )

    return relationships

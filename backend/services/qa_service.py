
import re
from pathlib import Path

from backend.services.hybrid_search import hybrid_search
from backend.services.structural_query import (
    find_direct_callers,
    find_all_callers,
    find_symbol_exact,
)
from backend.services.relationship_store import get_relationships
from backend.services.repository_registry import get_repository


USAGE_QUESTION = re.compile(
    r"\b(where|who|used|usage|caller|callers|calls|called|"
    r"invoke|invoked|invocation|references|referenced)\b",
    re.IGNORECASE
)

MAX_EXPANSION_DEPTH = 3
MAX_EXPANDED_SYMBOLS = 8
MAX_SOURCE_FILE_SIZE = 1_000_000


def load_symbol(repository_id: str, symbol: dict):
    """Safely load a symbol's source code from the repository."""

    repository = get_repository(repository_id)

    if not repository:
        return None

    root = Path(repository["repository_path"]).resolve()
    relative_path = Path(symbol["file"])

    try:
        source_path = (root / relative_path).resolve()
        source_path.relative_to(root)
    except (ValueError, OSError):
        return None

    if not source_path.is_file():
        return None

    try:
        if source_path.stat().st_size > MAX_SOURCE_FILE_SIZE:
            return None

        source = source_path.read_text(encoding="utf-8")
        lines = source.splitlines()

        start = int(symbol["start_line"])
        end = int(symbol["end_line"])

        if start < 1 or end < start or start > len(lines):
            return None

        content = "\n".join(lines[start - 1:min(end, len(lines))])

        return {
            "file": symbol["file"],
            "name": symbol["name"],
            "type": symbol["type"],
            "start_line": start,
            "end_line": min(end, len(lines)),
            "content": content,
            "rrf_score": 0.0,
        }

    except (OSError, UnicodeDecodeError, KeyError, TypeError, ValueError):
        return None


def resolve_symbol(repository_id, symbol_name, preferred_file=None):
    """Resolve a symbol only when its definition is unambiguous."""

    if not symbol_name or symbol_name.startswith("<"):
        return None

    try:
        matches = find_symbol_exact(repository_id, symbol_name)
    except Exception:
        return None

    if preferred_file:
        same_file = [
            item for item in matches
            if item["file"] == preferred_file
        ]

        if len(same_file) == 1:
            return same_file[0]

        if len(same_file) > 1:
            return None

    if len(matches) == 1:
        return matches[0]

    return None


def expand_related_symbols(
    repository_id: str,
    relevant_chunks: list,
    max_depth: int = MAX_EXPANSION_DEPTH,
    max_expanded: int = MAX_EXPANDED_SYMBOLS,
):
    """
    Expand retrieved functions through internal AST relationships.

    Traverses:
      - Forward: functions called by the current function.
      - Backward: functions that call the current function.

    Ambiguous or unsafe symbol resolutions are skipped.
    """

    try:
        relationships = get_relationships(repository_id)
    except Exception:
        return relevant_chunks

    expanded_chunks = []
    queue = []

    visited = {
        (chunk.get("file"), chunk.get("name"), chunk.get("start_line"))
        for chunk in relevant_chunks
    }

    for chunk in relevant_chunks:
        if chunk.get("type") in ("function", "method"):
            queue.append((chunk, 0))

    expanded_count = 0

    while queue and expanded_count < max_expanded:
        current, depth = queue.pop(0)

        if depth >= max_depth:
            continue

        current_name = current.get("name")
        current_file = current.get("file")

        if not current_name or not current_file:
            continue

        neighbors = []

        for relationship in relationships:
            if relationship.get("classification") != "internal":
                continue

            relationship_file = relationship.get("file")
            caller = relationship.get("caller")
            callee = relationship.get(
                "resolved_callee",
                relationship.get("callee")
            )

            # Forward relationship:
            # current function calls another function in this file.
            if (
                relationship_file == current_file
                and caller == current_name
                and callee
            ):
                target = resolve_symbol(
                    repository_id,
                    callee,
                    preferred_file=current_file
                )

                if target:
                    neighbors.append(target)

            # Backward relationship:
            # another function calls the current function.
            if callee == current_name and caller:
                target = resolve_symbol(
                    repository_id,
                    caller,
                    preferred_file=relationship_file
                )

                if target:
                    neighbors.append(target)

        for symbol in neighbors:
            identity = (
                symbol["file"],
                symbol["name"],
                symbol["start_line"]
            )

            if identity in visited:
                continue

            visited.add(identity)

            chunk = load_symbol(repository_id, symbol)

            if not chunk:
                continue

            chunk["retrieval_method"] = "ast_bidirectional_expansion"
            chunk["expansion_depth"] = depth + 1

            expanded_chunks.append(chunk)
            queue.append((chunk, depth + 1))

            expanded_count += 1

            if expanded_count >= max_expanded:
                break

    return relevant_chunks + expanded_chunks


def answer_repository_question(
    repository_id: str,
    question: str,
    llm,
    embedding_model,
    top_k: int = 5
) -> dict:

    relevant_chunks = hybrid_search(
        repository_id=repository_id,
        question=question,
        embedding_model=embedding_model,
        top_k=top_k
    )

    if not relevant_chunks:
        return {
            "answer": "I couldn't find relevant code in this repository.",
            "sources": [],
            "structural_evidence": []
        }

    # Expand retrieved code in both directions through the AST index.
    relevant_chunks = expand_related_symbols(
        repository_id,
        relevant_chunks
    )

    context_parts = []

    for index, chunk in enumerate(relevant_chunks, start=1):
        context_parts.append(
            f"""
Source {index}
File: {chunk['file']}
Symbol: {chunk['name']}
Type: {chunk['type']}
Lines: {chunk.get('start_line')}–{chunk.get('end_line')}
Retrieval method: {chunk.get('retrieval_method', 'hybrid_search')}
Code:
{chunk['content']}
"""
        )

    structural_evidence = []

    # Preserve AST caller analysis for usage/caller questions.
    if USAGE_QUESTION.search(question):
        seen_symbols = set()

        for chunk in relevant_chunks:
            if chunk.get("type") not in ("function", "method"):
                continue

            symbol_name = chunk.get("name")

            if not symbol_name or symbol_name in seen_symbols:
                continue

            seen_symbols.add(symbol_name)

            try:
                direct_callers = find_direct_callers(
                    repository_id,
                    symbol_name
                )

                all_callers = find_all_callers(
                    repository_id,
                    symbol_name
                )

                structural_evidence.append({
                    "symbol": symbol_name,
                    "status": (
                        "callers_found"
                        if all_callers
                        else "no_internal_callers_found"
                    ),
                    "direct_callers": direct_callers,
                    "all_callers": all_callers
                })

            except Exception as error:
                structural_evidence.append({
                    "symbol": symbol_name,
                    "status": "analysis_unavailable",
                    "error": str(error),
                    "direct_callers": [],
                    "all_callers": []
                })

    structural_context = ""

    if structural_evidence:
        structural_context = (
            "\n\nAST STRUCTURAL CALLER ANALYSIS:\n"
            + str(structural_evidence)
        )

    context = "\n".join(context_parts) + structural_context

    messages = [
        {
            "role": "system",
            "content": """
You are an expert software engineer helping developers
understand software repositories.

Answer using ONLY the supplied repository code and structural evidence.

Rules:
1. Never invent code, callers, or functionality.
2. If context is insufficient, explicitly say so.
3. Explain reasoning clearly.
4. Do not invent file paths or line numbers.
5. Distinguish observed facts from assumptions.
6. For caller questions, prioritize AST STRUCTURAL CALLER ANALYSIS.
7. If status is no_internal_callers_found, say the indexed AST
   relationship data found no internal callers.
8. Do not claim this proves there are no runtime or external callers.
9. If analysis status is analysis_unavailable, say so instead of
   claiming no callers exist.
10. Include caller file names and line numbers only when supplied.
11. Use expanded source code to explain cross-file execution flows.
12. Do not assume a relationship exists unless the AST evidence shows it.
"""
        },
        {
            "role": "user",
            "content": f"""
Repository evidence:
{context}

Developer question:
{question}

Explain the answer using the available evidence.
"""
        }
    ]

    answer = llm.generate(messages)

    sources = []

    for chunk in relevant_chunks:
        sources.append({
            "file": chunk["file"],
            "start_line": chunk.get("start_line"),
            "end_line": chunk.get("end_line"),
            "name": chunk["name"],
            "type": chunk["type"],
            "content": chunk.get("content", ""),
            "rrf_score": chunk.get("rrf_score", 0.0),
            "retrieval_method": chunk.get(
                "retrieval_method",
                "hybrid_search"
            )
        })

    return {
        "answer": answer,
        "sources": sources,
        "structural_evidence": structural_evidence
    }

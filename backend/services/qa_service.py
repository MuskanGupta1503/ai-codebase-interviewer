import re

from backend.services.hybrid_search import hybrid_search
from backend.services.structural_query import (
    find_direct_callers,
    find_all_callers
)


USAGE_QUESTION = re.compile(
    r"\b(where|who|used|usage|caller|callers|calls|called|"
    r"invoke|invoked|invocation|references|referenced)\b",
    re.IGNORECASE
)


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

    context_parts = []

    for index, chunk in enumerate(relevant_chunks, start=1):
        context_parts.append(
            f"""
Source {index}
File: {chunk['file']}
Symbol: {chunk['name']}
Type: {chunk['type']}
Code:
{chunk['content']}
"""
        )

    structural_evidence = []

    # Use the AST relationship index for usage/caller questions.
    if USAGE_QUESTION.search(question):
        seen_symbols = set()

        for chunk in relevant_chunks:
            if chunk.get("type") != "function":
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
            "rrf_score": chunk["rrf_score"]
        })

    return {
        "answer": answer,
        "sources": sources,
        "structural_evidence": structural_evidence
    }

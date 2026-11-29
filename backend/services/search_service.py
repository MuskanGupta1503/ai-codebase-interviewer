
import re

STOPWORDS = {
    "where", "how", "does", "what", "which", "when",
    "is", "are", "the", "a", "an", "in", "on", "at",
    "to", "of", "and", "or", "it", "this", "that",
    "implemented", "implementation", "work", "works",
    "function", "operation", "explain", "show", "find"
}

SYNONYMS = {
    "addition": ["add", "sum", "plus"],
    "adding": ["add", "sum"],
    "multiplication": ["multiply", "product"],
    "subtraction": ["subtract", "difference"],
    "division": ["divide", "quotient"],
    "authentication": ["auth", "login"],
    "database": ["db", "repository"],
}


def search_code(chunks: list, query: str, top_k: int = 5) -> list:

    query_terms = re.findall(
        r"[a-zA-Z_][a-zA-Z0-9_]*",
        query.lower()
    )

    terms = set()

    for term in query_terms:
        if term not in STOPWORDS and len(term) > 1:
            terms.add(term)

        for synonym in SYNONYMS.get(term, []):
            terms.add(synonym)

    if not terms:
        return []

    results = []

    for chunk in chunks:
        content = chunk["content"].lower()

        score = 0
        matched_terms = []

        for term in terms:
            count = len(re.findall(
                r"\b" + re.escape(term) + r"\b",
                content
            ))

            if count:
                score += count * 2
                matched_terms.append(term)

        if score > 0:
            results.append({
                **chunk,
                "score": score,
                "matched_terms": matched_terms
            })

    results.sort(
        key=lambda item: item["score"],
        reverse=True
    )

    return results[:top_k]

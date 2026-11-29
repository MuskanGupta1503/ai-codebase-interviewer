
from backend.services.vector_store import search_similar_code
from backend.services.keyword_search import search_keyword_code


def hybrid_search(
    repository_id,
    question,
    embedding_model,
    top_k=5,
    max_distance=0.8,
    rrf_k=60
):
    semantic_results = search_similar_code(
        repository_id=repository_id,
        question=question,
        embedding_model=embedding_model,
        top_k=top_k,
        max_distance=max_distance
    )

    keyword_results = search_keyword_code(
        repository_id=repository_id,
        question=question,
        top_k=top_k
    )

    combined = {}

    def get_key(result):
        return (
            result["file"],
            result.get("start_line"),
            result.get("end_line"),
            result["name"],
            result["type"]
        )

    for rank, result in enumerate(semantic_results, start=1):
        key = get_key(result)

        combined[key] = {
            **result,
            "rrf_score": 1 / (rrf_k + rank)
        }

    for rank, result in enumerate(keyword_results, start=1):
        key = get_key(result)

        if key in combined:
            combined[key]["rrf_score"] += 1 / (rrf_k + rank)
        else:
            combined[key] = {
                **result,
                "rrf_score": 1 / (rrf_k + rank),
                "distance": None
            }

    ranked_results = sorted(
        combined.values(),
        key=lambda item: item["rrf_score"],
        reverse=True
    )

    return ranked_results[:top_k]

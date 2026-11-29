import os
from functools import lru_cache

from backend.services.llm.llm_factory import get_llm_provider


@lru_cache(maxsize=1)
def get_embedding_model():
    from backend.services.embedding_service import get_embedding_model as load_model
    return load_model()


@lru_cache(maxsize=1)
def get_llm():
    api_key = os.environ.get("GROQ_API_KEY")

    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY is not configured. Add it to the environment."
        )

    return get_llm_provider("groq", api_key)


from backend.services.llm.groq_provider import GroqProvider


def get_llm_provider(provider: str, api_key: str):

    if provider == "groq":
        return GroqProvider(api_key=api_key)

    raise ValueError(f"Unsupported LLM provider: {provider}")

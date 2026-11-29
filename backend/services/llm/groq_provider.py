
from groq import Groq
from backend.services.llm.base import BaseLLMProvider


class GroqProvider(BaseLLMProvider):

    def __init__(
        self,
        api_key: str,
        model: str = "openai/gpt-oss-20b"
    ):
        if not api_key:
            raise ValueError("Groq API key is required.")

        self.client = Groq(api_key=api_key)
        self.model = model

    def generate(self, messages: list, temperature: float = 0.2) -> str:

        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_completion_tokens=2048
        )

        return response.choices[0].message.content or ""

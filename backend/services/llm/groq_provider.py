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
        token_budgets = [4096, 6144, 8192]
        diagnostics = []

        for attempt, token_budget in enumerate(token_budgets, start=1):
            attempt_messages = [dict(message) for message in messages]

            if attempt > 1:
                attempt_messages.append({
                    "role": "user",
                    "content": (
                        "Retry the response. Return the complete requested "
                        "answer in the message content."
                    )
                })

            response = self.client.chat.completions.create(
                model=self.model,
                messages=attempt_messages,
                temperature=temperature,
                max_completion_tokens=token_budget
            )

            if not response.choices:
                diagnostics.append(f"Attempt {attempt}: no choices returned.")
                continue

            choice = response.choices[0]
            message = choice.message
            content = message.content
            finish_reason = choice.finish_reason
            refusal = getattr(message, "refusal", None)

            if isinstance(content, str) and content.strip():
                return content

            if refusal:
                raise RuntimeError(f"Groq refused the request: {refusal}")

            diagnostics.append(
                f"Attempt {attempt}: empty content; "
                f"finish_reason={finish_reason}; "
                f"token_budget={token_budget}"
            )

        raise RuntimeError(
            "Groq failed to return usable content after 3 attempts. "
            + " | ".join(diagnostics)
        )


from abc import ABC, abstractmethod


class BaseLLMProvider(ABC):

    @abstractmethod
    def generate(self, messages: list, temperature: float = 0.2) -> str:
        """Generate a response from a list of chat messages."""
        pass

import json
import logging
from typing import AsyncGenerator, Dict, List, Optional
import httpx

from app.core.config import Settings, get_settings
from app.services.llm.base import BaseLLMProvider, LLMProviderError

logger = logging.getLogger("app.llm.ollama")


class OllamaProvider(BaseLLMProvider):
    """Local Ollama provider implementation."""

    name: str = "ollama"

    def __init__(
        self,
        base_url: Optional[str] = None,
        model_name: Optional[str] = None,
        settings: Optional[Settings] = None,
    ):
        self.settings = settings or get_settings()
        self.base_url = (base_url or self.settings.OLLAMA_BASE_URL).rstrip("/")
        self.model = model_name or self.settings.OLLAMA_MODEL

    def is_available(self) -> bool:
        """Check if local Ollama base URL is configured."""
        return bool(self.base_url)

    async def generate_response(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> str:
        """Generate response via Ollama /api/chat."""
        url = f"{self.base_url}/api/chat"
        formatted = []
        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})
        formatted.extend(messages)

        payload = {
            "model": self.model,
            "messages": formatted,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }

        async with httpx.AsyncClient(timeout=90.0) as client:
            try:
                response = await client.post(url, json=payload)
                if response.status_code != 200:
                    raise LLMProviderError(
                        f"Ollama returned status {response.status_code}",
                        provider=self.name,
                        status_code=response.status_code,
                    )
                data = response.json()
                return data.get("message", {}).get("content", "")
            except httpx.RequestError as exc:
                raise LLMProviderError(
                    f"Ollama connection failed: {exc}",
                    provider=self.name,
                    retryable=True,
                ) from exc

    async def stream_response(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> AsyncGenerator[str, None]:
        """Stream response via Ollama streaming /api/chat."""
        url = f"{self.base_url}/api/chat"
        formatted = []
        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})
        formatted.extend(messages)

        payload = {
            "model": self.model,
            "messages": formatted,
            "stream": True,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }

        async with httpx.AsyncClient(timeout=90.0) as client:
            try:
                async with client.stream("POST", url, json=payload) as response:
                    if response.status_code != 200:
                        raise LLMProviderError(
                            f"Ollama streaming returned status {response.status_code}",
                            provider=self.name,
                            status_code=response.status_code,
                        )
                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        try:
                            chunk = json.loads(line)
                            content = chunk.get("message", {}).get("content", "")
                            if content:
                                yield content
                        except json.JSONDecodeError:
                            continue
            except httpx.RequestError as exc:
                raise LLMProviderError(
                    f"Ollama connection failed: {exc}",
                    provider=self.name,
                    retryable=True,
                ) from exc

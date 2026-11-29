import json
import logging
from typing import AsyncGenerator, Dict, List, Optional
import httpx

from app.core.config import Settings, get_settings
from app.services.llm.base import BaseLLMProvider, LLMProviderError

logger = logging.getLogger("app.llm.groq")


class GroqProvider(BaseLLMProvider):
    """Groq Llama provider implementation for fast fallback responses."""

    name: str = "groq"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        settings: Optional[Settings] = None,
    ):
        self.settings = settings or get_settings()
        self.api_key = api_key or self.settings.GROQ_API_KEY
        self.model = model_name or self.settings.GROQ_MODEL
        self.endpoint = "https://api.groq.com/openai/v1/chat/completions"

    def is_available(self) -> bool:
        """Verify if a valid Groq API key is configured."""
        return bool(self.api_key and self.api_key.strip() and not self.api_key.startswith("xai-"))

    def _format_messages(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str,
    ) -> List[Dict[str, str]]:
        formatted = []
        if system_prompt:
            formatted.append({"role": "system", "content": system_prompt})
        for msg in messages:
            formatted.append({"role": msg["role"], "content": msg["content"]})
        return formatted

    async def generate_response(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> str:
        """Generate complete response via Groq chat completions."""
        if not self.is_available():
            raise LLMProviderError(
                "Groq API key is not configured.",
                provider=self.name,
                retryable=False,
            )

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": self._format_messages(messages, system_prompt),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            try:
                response = await client.post(self.endpoint, headers=headers, json=payload)
                if response.status_code != 200:
                    err_msg = f"Groq API returned HTTP {response.status_code}: {response.text}"
                    logger.error(err_msg)
                    raise LLMProviderError(
                        err_msg,
                        provider=self.name,
                        status_code=response.status_code,
                        retryable=(response.status_code in (429, 500, 503)),
                    )

                data = response.json()
                choices = data.get("choices", [])
                if not choices:
                    raise LLMProviderError(
                        "No choices returned by Groq.",
                        provider=self.name,
                    )
                return choices[0].get("message", {}).get("content", "")

            except httpx.RequestError as exc:
                logger.error(f"Network error communicating with Groq: {exc}")
                raise LLMProviderError(
                    f"Groq connection failed: {exc}",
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
        """Stream response tokens via Groq SSE endpoint."""
        if not self.is_available():
            raise LLMProviderError(
                "Groq API key is not configured.",
                provider=self.name,
                retryable=False,
            )

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": self._format_messages(messages, system_prompt),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            try:
                async with client.stream("POST", self.endpoint, headers=headers, json=payload) as response:
                    if response.status_code != 200:
                        content = await response.aread()
                        err_msg = f"Groq streaming returned HTTP {response.status_code}: {content.decode('utf-8', errors='ignore')}"
                        logger.error(err_msg)
                        raise LLMProviderError(
                            err_msg,
                            provider=self.name,
                            status_code=response.status_code,
                            retryable=(response.status_code in (429, 500, 503)),
                        )

                    async for line in response.aiter_lines():
                        line = line.strip()
                        if not line or not line.startswith("data: "):
                            continue

                        data_str = line[6:].strip()
                        if data_str == "[DONE]":
                            break

                        try:
                            chunk = json.loads(data_str)
                            choices = chunk.get("choices", [])
                            if choices:
                                delta = choices[0].get("delta", {})
                                text = delta.get("content", "")
                                if text:
                                    yield text
                        except json.JSONDecodeError:
                            continue

            except httpx.RequestError as exc:
                logger.error(f"Network error in Groq streaming: {exc}")
                raise LLMProviderError(
                    f"Groq streaming connection failed: {exc}",
                    provider=self.name,
                    retryable=True,
                ) from exc

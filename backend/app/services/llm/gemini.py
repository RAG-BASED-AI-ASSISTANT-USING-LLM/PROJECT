import json
import logging
from typing import AsyncGenerator, Dict, List, Optional
import httpx

from app.core.config import Settings, get_settings
from app.services.llm.base import BaseLLMProvider, LLMProviderError

logger = logging.getLogger("app.llm.gemini")


class GeminiProvider(BaseLLMProvider):
    """Google Gemini Flash provider implementation using asynchronous HTTP API."""

    name: str = "gemini"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        settings: Optional[Settings] = None,
    ):
        self.settings = settings or get_settings()
        self.api_key = api_key or self.settings.GEMINI_API_KEY
        self.model = model_name or self.settings.GEMINI_MODEL
        self.base_url = "https://generativelanguage.googleapis.com/v1beta/models"

    def is_available(self) -> bool:
        """Verify if a Gemini API key is configured."""
        return bool(self.api_key and self.api_key.strip())

    def _format_payload(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str,
        temperature: float,
        max_tokens: int,
    ) -> Dict:
        """Format standard chat messages into Gemini API JSON schema."""
        contents = []
        for msg in messages:
            role = "user" if msg["role"] == "user" else "model"
            contents.append({"role": role, "parts": [{"text": msg["content"]}]})

        gen_config: Dict = {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        }
        # Check if structured JSON output is requested
        combined_text = (system_prompt + " " + " ".join(m.get("content", "") for m in messages)).lower()
        if "raw json object" in combined_text or "return valid json" in combined_text or "in json format" in combined_text:
            gen_config["responseMimeType"] = "application/json"

        payload: Dict = {
            "contents": contents,
            "generationConfig": gen_config,
        }
        if system_prompt:
            payload["system_instruction"] = {
                "parts": [{"text": system_prompt}]
            }
        return payload

    async def generate_response(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ) -> str:
        """Generate response via Gemini generateContent endpoint."""
        if not self.is_available():
            raise LLMProviderError(
                "Gemini API key is not configured.",
                provider=self.name,
                retryable=False,
            )

        payload = self._format_payload(messages, system_prompt, temperature, max_tokens)
        models_to_try = [self.model]
        for alt in ["gemini-3-flash-preview", "gemini-3.1-flash-lite", "gemini-3.6-flash"]:
            if alt not in models_to_try:
                models_to_try.append(alt)

        async with httpx.AsyncClient(timeout=60.0) as client:
            last_err_msg = ""
            last_status = 500
            for target_model in models_to_try:
                url = f"{self.base_url}/{target_model}:generateContent?key={self.api_key}"
                try:
                    response = await client.post(url, json=payload)
                    if response.status_code == 200:
                        data = response.json()
                        candidates = data.get("candidates", [])
                        if not candidates:
                            continue
                        parts = candidates[0].get("content", {}).get("parts", [])
                        if not parts:
                            return ""
                        return "".join(part.get("text", "") for part in parts)

                    last_status = response.status_code
                    last_err_msg = f"Gemini API ({target_model}) returned status {response.status_code}: {response.text}"
                    if response.status_code in (429, 500, 503) and target_model != models_to_try[-1]:
                        logger.warning(f"Gemini model '{target_model}' returned {response.status_code}. Failing over to '{models_to_try[-1]}'...")
                        continue

                except httpx.RequestError as exc:
                    logger.warning(f"Network error on '{target_model}': {exc}")
                    if target_model != models_to_try[-1]:
                        continue
                    raise LLMProviderError(
                        f"Gemini connection failed: {exc}",
                        provider=self.name,
                        retryable=True,
                    ) from exc

            logger.error(last_err_msg)
            raise LLMProviderError(
                last_err_msg,
                provider=self.name,
                status_code=last_status,
                retryable=(last_status in (429, 500, 503)),
            )

    async def stream_response(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str,
        temperature: float = 0.3,
        max_tokens: int = 2048,
    ) -> AsyncGenerator[str, None]:
        """Stream response tokens via Gemini streamGenerateContent SSE endpoint."""
        if not self.is_available():
            raise LLMProviderError(
                "Gemini API key is not configured.",
                provider=self.name,
                retryable=False,
            )

        url = f"{self.base_url}/{self.model}:streamGenerateContent?alt=sse&key={self.api_key}"
        payload = self._format_payload(messages, system_prompt, temperature, max_tokens)

        async with httpx.AsyncClient(timeout=60.0) as client:
            try:
                async with client.stream("POST", url, json=payload) as response:
                    if response.status_code != 200:
                        content = await response.aread()
                        err_msg = f"Gemini streaming returned HTTP {response.status_code}: {content.decode('utf-8', errors='ignore')}"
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

                        json_str = line[6:].strip()
                        try:
                            chunk_data = json.loads(json_str)
                            candidates = chunk_data.get("candidates", [])
                            if candidates:
                                parts = candidates[0].get("content", {}).get("parts", [])
                                for part in parts:
                                    text = part.get("text", "")
                                    if text:
                                        yield text
                        except json.JSONDecodeError:
                            continue

            except httpx.RequestError as exc:
                logger.error(f"Network error in Gemini streaming: {exc}")
                raise LLMProviderError(
                    f"Gemini streaming connection failed: {exc}",
                    provider=self.name,
                    retryable=True,
                ) from exc

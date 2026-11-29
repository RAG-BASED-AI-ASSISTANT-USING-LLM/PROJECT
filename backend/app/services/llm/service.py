import logging
from typing import AsyncGenerator, Dict, List, Optional, Tuple

from app.core.config import Settings, get_settings
from app.services.llm.base import BaseLLMProvider, LLMProviderError
from app.services.llm.gemini import GeminiProvider
from app.services.llm.groq import GroqProvider
from app.services.llm.mock import MockLLMProvider
from app.services.llm.ollama import OllamaProvider

logger = logging.getLogger("app.llm.service")


class LLMService:
    """Core orchestration service for LLM providers with automatic fallback handling."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        providers: Optional[Dict[str, BaseLLMProvider]] = None,
    ):
        self.settings = settings or get_settings()
        self.is_test_env = self.settings.APP_ENV == "test"

        if providers:
            self._providers = dict(providers)
        else:
            self._providers: Dict[str, BaseLLMProvider] = {
                "gemini": GeminiProvider(settings=self.settings),
                "groq": GroqProvider(settings=self.settings),
                "ollama": OllamaProvider(settings=self.settings),
                "mock": MockLLMProvider(),
            }

        self._active_provider_name = self.settings.LLM_PROVIDER.lower()
        if self.is_test_env and self._active_provider_name not in ("mock", "gemini", "groq"):
            self._active_provider_name = "mock"

    @property
    def active_provider_name(self) -> str:
        return self._active_provider_name

    def get_provider(self, name: str) -> Optional[BaseLLMProvider]:
        return self._providers.get(name.lower())

    def get_active_provider(self) -> BaseLLMProvider:
        provider = self._providers.get(self._active_provider_name)
        if not provider:
            logger.warning(
                f"Configured provider '{self._active_provider_name}' not found; defaulting to mock."
            )
            return self._providers["mock"]
        return provider

    def switch_provider(self, name: str) -> None:
        """Switch the primary active provider."""
        clean_name = name.lower().strip()
        if clean_name not in self._providers:
            raise ValueError(f"Unknown LLM provider '{clean_name}'. Available: {list(self._providers.keys())}")
        self._active_provider_name = clean_name
        logger.info(f"Switched active LLM provider to '{clean_name}'")

    def _determine_fallback_chain(self) -> List[BaseLLMProvider]:
        """Determine prioritized fallback chain based on configuration."""
        chain: List[BaseLLMProvider] = []
        primary = self.get_active_provider()
        chain.append(primary)

        # Fallback hierarchy
        if primary.name == "gemini":
            if "groq" in self._providers and self._providers["groq"].is_available():
                chain.append(self._providers["groq"])
        elif primary.name == "groq":
            if "gemini" in self._providers and self._providers["gemini"].is_available():
                chain.append(self._providers["gemini"])

        # Only include mock as fallback in test environment or when mock is primary
        if self.is_test_env or primary.name == "mock":
            if "mock" in self._providers and self._providers["mock"] not in chain:
                chain.append(self._providers["mock"])

        return chain

    async def generate(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> Tuple[str, str]:
        """Generate response with automatic provider failover.

        Returns:
            Tuple[str, str]: (generated_text, provider_name_used)
        """
        temp = temperature if temperature is not None else self.settings.LLM_TEMPERATURE
        tokens = max_tokens if max_tokens is not None else self.settings.LLM_MAX_TOKENS

        chain = self._determine_fallback_chain()
        last_error: Optional[Exception] = None

        for provider in chain:
            # Skip provider if credentials missing and not mock
            if not provider.is_available() and provider.name != "mock":
                logger.debug(f"Provider '{provider.name}' skipped: credentials not available.")
                continue

            try:
                logger.info(f"Attempting response generation with provider '{provider.name}'")
                response_text = await provider.generate_response(
                    messages=messages,
                    system_prompt=system_prompt,
                    temperature=temp,
                    max_tokens=tokens,
                )
                return response_text, provider.name
            except Exception as exc:
                logger.warning(
                    f"LLM provider '{provider.name}' failed during generation: {exc}. Attempting fallback..."
                )
                last_error = exc

        # If all candidates failed, fallback to mock if available
        if "mock" in self._providers:
            logger.warning("All configured LLM providers failed; falling back to MockLLMProvider.")
            text = await self._providers["mock"].generate_response(
                messages, system_prompt, temp, tokens
            )
            return text, "mock"

        raise RuntimeError(f"All LLM providers failed. Last error: {last_error}")

    async def stream(
        self,
        messages: List[Dict[str, str]],
        system_prompt: str,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> AsyncGenerator[str, None]:
        """Stream response tokens with fallback to alternate provider on connection failure."""
        temp = temperature if temperature is not None else self.settings.LLM_TEMPERATURE
        tokens = max_tokens if max_tokens is not None else self.settings.LLM_MAX_TOKENS

        chain = self._determine_fallback_chain()

        for provider in chain:
            if not provider.is_available() and provider.name != "mock":
                continue

            tokens_yielded = 0
            try:
                logger.info(f"Attempting streaming with provider '{provider.name}'")
                async for chunk in provider.stream_response(
                    messages=messages,
                    system_prompt=system_prompt,
                    temperature=temp,
                    max_tokens=tokens,
                ):
                    tokens_yielded += 1
                    yield chunk
                # Stream completed successfully
                return
            except Exception as exc:
                logger.warning(
                    f"LLM streaming provider '{provider.name}' failed: {exc}. Trying fallback..."
                )
                if tokens_yielded > 0:
                    logger.error("Tokens were already emitted before failure; stopping stream.")
                    return

        if "mock" in self._providers:
            logger.warning("All LLM providers failed or exhausted; falling back to MockLLMProvider.")
            async for chunk in self._providers["mock"].stream_response(
                messages, system_prompt, temp, tokens
            ):
                yield chunk
            return

        raise RuntimeError("No available LLM providers for streaming.")


_llm_service: Optional[LLMService] = None


def get_llm_service() -> LLMService:
    """Retrieve singleton LLMService instance."""
    global _llm_service
    if _llm_service is None:
        _llm_service = LLMService()
    return _llm_service

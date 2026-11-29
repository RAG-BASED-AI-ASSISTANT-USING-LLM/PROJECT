import logging
import hashlib
from typing import List, Optional
from app.core.config import Settings, get_settings

logger = logging.getLogger("app.embedding")


class EmbeddingService:
    """Embedding service abstraction.

    Generates dense vector embeddings using SentenceTransformers (default: BAAI/bge-small-en-v1.5).
    In test environments (APP_ENV="test"), generates deterministic mock embeddings of matching
    dimensions (384-dim) for fast, isolated test execution without GPU/CPU neural inference.
    """

    def __init__(self, model_name: Optional[str] = None, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self.model_name = model_name or self.settings.EMBEDDING_MODEL_NAME
        self.is_test_env = self.settings.APP_ENV == "test"
        self._model = None
        self._dimension = 384
        self._query_cache: dict[str, List[float]] = {}

    @property
    def dimension(self) -> int:
        return self._dimension

    def _get_model(self):
        """Lazy loader for SentenceTransformer model."""
        if self._model is None and not self.is_test_env:
            try:
                from sentence_transformers import SentenceTransformer

                logger.info(f"Loading SentenceTransformer embedding model: {self.model_name}")
                self._model = SentenceTransformer(self.model_name)
                # Read dimension from model if available
                if hasattr(self._model, "get_sentence_embedding_dimension"):
                    self._dimension = self._model.get_sentence_embedding_dimension()
                logger.info(f"Loaded embedding model '{self.model_name}' (dim={self._dimension})")
            except Exception as exc:
                logger.error(f"Failed to load SentenceTransformer model '{self.model_name}': {exc}")
                raise RuntimeError(f"Embedding model initialization failed: {exc}") from exc
        return self._model

    def _generate_deterministic_vector(self, text: str) -> List[float]:
        """Generate a deterministic 384-dimensional unit vector from text hash for tests."""
        h = hashlib.sha256(text.encode("utf-8")).digest()
        # Seed pseudo-random values deterministically from hash bytes
        raw_vals = [float((b + i * 3) % 100) / 100.0 for i, b in enumerate(h * 12)]
        raw_vals = raw_vals[: self._dimension]
        # Normalize to unit length
        norm = sum(x * x for x in raw_vals) ** 0.5 or 1.0
        return [x / norm for x in raw_vals]

    def generate_embeddings(self, texts: List[str]) -> List[List[float]]:
        """Generate dense vector embeddings for a batch of text strings.

        Args:
            texts: List of text strings to embed.

        Returns:
            List[List[float]]: List of 384-dimensional floating point vectors.
        """
        if not texts:
            return []

        if self.is_test_env:
            return [self._generate_deterministic_vector(t) for t in texts]

        model = self._get_model()
        try:
            # normalize_embeddings=True calculates L2 normalized vectors optimal for Cosine similarity
            embeddings = model.encode(
                texts,
                batch_size=32,
                show_progress_bar=False,
                normalize_embeddings=True,
            )
            # Convert numpy array to standard python list of lists
            return [vec.tolist() for vec in embeddings]
        except Exception as exc:
            logger.error(f"Error generating embeddings with model '{self.model_name}': {exc}")
            raise RuntimeError(f"Embedding generation failed: {exc}") from exc

    def generate_query_embedding(self, query: str) -> List[float]:
        """Generate a single vector embedding for a query string."""
        if not query:
            return [0.0] * self._dimension

        cleaned = query.strip()
        if cleaned in self._query_cache:
            return self._query_cache[cleaned]

        vectors = self.generate_embeddings([cleaned])
        vec = vectors[0]
        if len(self._query_cache) >= 500:
            self._query_cache.clear()
        self._query_cache[cleaned] = vec
        return vec


_embedding_service: Optional[EmbeddingService] = None


def get_embedding_service(model_name: Optional[str] = None) -> EmbeddingService:
    """Retrieve singleton EmbeddingService instance."""
    global _embedding_service
    if _embedding_service is None or (model_name is not None and model_name != _embedding_service.model_name):
        _embedding_service = EmbeddingService(model_name=model_name)
    return _embedding_service

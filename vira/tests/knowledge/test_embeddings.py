"""Embedding provider configuration and retrieval health."""
import unittest

from vira.knowledge.memory import embeddings


class EmbeddingProviderTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        embeddings.reset_embedding_provider()

    async def test_hash_provider_status_and_health(self):
        embeddings.configure_embedding_provider("hash")
        status = embeddings.embedding_status()
        self.assertEqual(status["provider"], "hash")
        self.assertEqual(status["dimensions"], 256)
        health = await embeddings.embedding_health()
        self.assertTrue(health["ok"])
        self.assertEqual(health["dimensions"], 256)
        self.assertGreaterEqual(health["latency_ms"], 0)

    async def test_ollama_provider_records_fallback(self):
        embeddings.configure_embedding_provider(
            "ollama", model="nomic-embed-text",
            base_url="http://127.0.0.1:9", timeout=0.2)
        health = await embeddings.embedding_health()
        self.assertTrue(health["ok"])  # hashed fallback
        self.assertEqual(health["provider"], "ollama")
        self.assertTrue(health["fallback"])
        self.assertGreaterEqual(health["fallback_count"], 1)
        self.assertTrue(health["last_error"])


if __name__ == "__main__":
    unittest.main()

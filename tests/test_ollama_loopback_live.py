"""Optional live check against a loopback Ollama server with muse-glimmer-1.5.

The test skips when Ollama is not running on 127.0.0.1:11434 or when the model
is not present. It never starts, downloads or stops anything.
"""

from __future__ import annotations

import unittest

from offgrid.local_endpoint import (
    LocalEndpointError,
    LoopbackEndpointProvider,
    check_loopback_endpoint,
)
from offgrid.models import Message

OLLAMA_URL = "http://127.0.0.1:11434/v1"
OLLAMA_MODEL = "muse-glimmer-1.5"


class LiveOllamaLoopbackTests(unittest.TestCase):
    def test_live_loopback_ollama_chat_when_model_is_present(self) -> None:
        try:
            info = check_loopback_endpoint(OLLAMA_URL, OLLAMA_MODEL, timeout=1.5)
        except LocalEndpointError as exc:
            self.skipTest("loopback Ollama endpoint is not usable: " + str(exc))
        if not info.get("reachable"):
            self.skipTest(
                "Ollama is not running on loopback: " + str(info.get("error") or "")
            )
        if not info.get("model_found"):
            self.skipTest(OLLAMA_MODEL + " is not present in the loopback Ollama server")
        provider = LoopbackEndpointProvider(OLLAMA_URL, OLLAMA_MODEL, request_timeout=120.0)
        completion = provider.chat(
            [Message(role="user", content="Reply with the single word: ready")],
            max_tokens=32,
        )
        self.assertIsInstance(completion.text, str)
        self.assertTrue(completion.text.strip())
        self.assertEqual(provider.last_source.get("kind"), "local_endpoint")
        self.assertEqual(provider.last_source.get("endpoint_safe"), OLLAMA_URL)


if __name__ == "__main__":
    unittest.main()

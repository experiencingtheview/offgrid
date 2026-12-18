import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from offgrid.config import Config
from offgrid.model_names import (
    ModelNameError,
    config_for_model,
    load_registry,
    parse_wake_phrase,
)
from offgrid.studio import StudioServer


class ModelRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.config = Config(endpoint="http://127.0.0.1:8080/v1", model="default")
        self.registry = load_registry(self.config, self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_names_are_saved_with_the_workspace_and_reloaded(self):
        entry = self.registry.add(
            "Ada", "http://127.0.0.1:8080/v1", "qwen2.5-coder-7b"
        )
        self.assertEqual(entry.name, "Ada")
        path = self.root / ".offgrid" / "models.json"
        self.assertTrue(path.is_file())
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(payload["models"][0]["name"], "Ada")

        reloaded = load_registry(self.config, self.root)
        self.assertEqual(reloaded.names(), ("Ada",))
        self.assertEqual(reloaded.resolve("ada").model, "qwen2.5-coder-7b")

    def test_duplicate_reserved_and_invalid_names_are_rejected(self):
        self.registry.add("Ada", "http://127.0.0.1:8080/v1", "one")
        with self.assertRaises(ModelNameError):
            self.registry.add("ada", "http://127.0.0.1:8081/v1", "two")
        with self.assertRaises(ModelNameError):
            self.registry.add("offgrid", "http://127.0.0.1:8080/v1", "two")
        with self.assertRaises(ModelNameError):
            self.registry.add("bad/name", "http://127.0.0.1:8080/v1", "two")

    def test_remote_endpoints_require_explicit_permission(self):
        with self.assertRaises(ModelNameError):
            self.registry.add("Remote", "http://example.com/v1", "m")
        allowed = Config(allow_remote=True)
        registry = load_registry(allowed, self.root)
        entry = registry.add("Remote", "http://example.com/v1", "m")
        self.assertEqual(entry.endpoint, "http://example.com/v1")

    def test_rename_and_remove(self):
        self.registry.add("Ada", "http://127.0.0.1:8080/v1", "m")
        renamed = self.registry.rename("Ada", "Grace")
        self.assertEqual(renamed.name, "Grace")
        self.assertEqual(self.registry.names(), ("Grace",))
        self.assertTrue(self.registry.remove("grace"))
        self.assertFalse(self.registry.remove("Grace"))
        self.assertEqual(load_registry(self.config, self.root).names(), ())

    def test_credentials_and_query_strings_are_not_stored(self):
        for endpoint in (
            "http://user:password@127.0.0.1:8080/v1",
            "http://127.0.0.1:8080/v1?token=secret",
            "http://127.0.0.1:8080/v1#fragment",
            "http://127.0.0.1:bad/v1",
        ):
            with self.assertRaises(ModelNameError):
                self.registry.add("Unsafe", endpoint, "m")

    @unittest.skipUnless(hasattr(os, "symlink"), "symbolic links are unavailable")
    def test_save_does_not_follow_a_predicted_temporary_symlink(self):
        destination = self.root / ".offgrid" / "models.json"
        destination.parent.mkdir(parents=True, exist_ok=True)
        victim = self.root / "victim.txt"
        victim.write_text("keep this", encoding="utf-8")
        try:
            (destination.parent / "models.json.tmp").symlink_to(victim)
        except OSError as exc:
            self.skipTest(f"symbolic links are unavailable: {exc}")
        self.registry.add("Ada", "http://127.0.0.1:8080/v1", "m")
        self.assertEqual(victim.read_text(encoding="utf-8"), "keep this")
        self.assertTrue(destination.is_file())

    def test_bad_file_is_reported_without_crashing(self):
        path = self.root / ".offgrid" / "models.json"
        path.parent.mkdir(parents=True)
        path.write_text("{not json", encoding="utf-8")
        registry = load_registry(self.config, self.root)
        self.assertEqual(registry.names(), ())
        self.assertTrue(registry.warnings)

    def test_config_copy_targets_the_named_model(self):
        entry = self.registry.add(
            "Ada", "http://127.0.0.1:8080/v1", "qwen2.5-coder-7b"
        )
        copied = config_for_model(self.config, entry)
        self.assertEqual(copied.endpoint, "http://127.0.0.1:8080/v1")
        self.assertEqual(copied.endpoints, ())
        self.assertEqual(copied.model, "qwen2.5-coder-7b")
        self.assertEqual(self.config.model, "default")


class WakePhraseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.registry = load_registry(Config(), Path(self.temp.name))
        self.registry.add("Ada", "http://127.0.0.1:8080/v1", "ada-model")
        self.registry.add("Ada Lovelace", "http://127.0.0.1:8081/v1", "long-model")

    def tearDown(self):
        self.temp.cleanup()

    def test_longest_name_wins_and_the_request_is_kept(self):
        entry, rest = parse_wake_phrase(
            "Hey Ada Lovelace, please check the tests", self.registry
        )
        self.assertIsNotNone(entry)
        self.assertEqual(entry.name, "Ada Lovelace")
        self.assertEqual(rest, "please check the tests")

    def test_case_and_punctuation_are_tolerated(self):
        entry, rest = parse_wake_phrase("hey ada: write a test", self.registry)
        self.assertIsNotNone(entry)
        self.assertEqual(entry.name, "Ada")
        self.assertEqual(rest, "write a test")

    def test_wake_phrase_without_a_request_and_boundaries(self):
        entry, rest = parse_wake_phrase("hey Ada", self.registry)
        self.assertIsNotNone(entry)
        self.assertEqual(rest, "")
        entry, rest = parse_wake_phrase("hey Adam do this", self.registry)
        self.assertIsNone(entry)
        self.assertEqual(rest, "hey Adam do this")
        entry, rest = parse_wake_phrase("write a test", self.registry)
        self.assertIsNone(entry)
        self.assertEqual(rest, "write a test")


class NamedModelStudioTests(unittest.TestCase):
    """The bundled Studio selector and chat route by the saved name."""

    class Runner:
        def __init__(self, registry):
            self.models = registry
            self.seen = []

        def run(self, task, model=""):
            self.seen.append((task, model))
            return {
                "content": "done: " + task,
                "usage": {"total_tokens": 3},
            }

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        config = Config(endpoint="http://127.0.0.1:8080/v1")
        registry = load_registry(config, self.root)
        registry.add("Ada", "http://127.0.0.1:8080/v1", "ada-model")
        self.runner = self.Runner(registry)
        self.server = StudioServer("127.0.0.1", 0, self.runner)
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()

    def tearDown(self):
        self.server.stop()
        self.thread.join(timeout=5)
        self.temp.cleanup()

    def request(self, path, method="GET", payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.server.port}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def test_models_and_chat_use_the_saved_name(self):
        status, body = self.request("/v1/models")
        self.assertEqual(status, 200)
        models = json.loads(body)["data"]
        self.assertEqual([entry["id"] for entry in models], ["Ada", "offgrid"])

        status, body = self.request(
            "/v1/chat/completions",
            "POST",
            {
                "model": "Ada",
                "messages": [{"role": "user", "content": "hello"}],
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["model"], "Ada")
        self.assertEqual(self.runner.seen, [("hello", "Ada")])

        status, body = self.request(
            "/v1/chat/completions",
            "POST",
            {
                "messages": [
                    {"role": "user", "content": "hey Ada, run the checks"}
                ]
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["model"], "Ada")
        self.assertEqual(self.runner.seen[-1], ("run the checks", "Ada"))

        status, body = self.request(
            "/v1/chat/completions",
            "POST",
            {
                "model": "Nobody",
                "messages": [{"role": "user", "content": "hello"}],
            },
        )
        self.assertEqual(status, 400)
        self.assertIn("Nobody", json.loads(body)["error"]["message"])

    def test_names_can_be_added_and_removed_through_studio(self):
        status, body = self.request(
            "/v1/offgrid/models",
            "POST",
            {
                "action": "add",
                "name": "Grace",
                "endpoint": "http://127.0.0.1:8081/v1",
                "model": "grace-model",
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            [entry["name"] for entry in json.loads(body)["models"]],
            ["Ada", "Grace"],
        )

        status, body = self.request("/v1/offgrid/models")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(body)["models"]), 2)

        status, body = self.request(
            "/v1/offgrid/models", "POST", {"action": "remove", "name": "Grace"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            [entry["name"] for entry in json.loads(body)["models"]], ["Ada"]
        )


if __name__ == "__main__":
    unittest.main()

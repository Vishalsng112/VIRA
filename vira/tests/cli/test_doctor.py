"""Tests for the first-run doctor checks (no Docker, Ollama or network needed)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vira.cli import doctor


class DoctorCheckTests(unittest.TestCase):
    def test_chatbot_states(self):
        self.assertEqual(doctor.check_chatbot({}).status, "fail")
        disabled = {"agents": [{"name": "Chatbot", "class": "ChatAgent", "enabled": False}]}
        self.assertEqual(doctor.check_chatbot(disabled).status, "fail")
        enabled = {"agents": [{"name": "Chatbot", "class": "ChatAgent", "enabled": True}]}
        self.assertEqual(doctor.check_chatbot(enabled).status, "ok")

    def test_master_key_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp) / "master.key"
            with mock.patch.dict(os.environ, {"VIRA_MASTER_KEY_FILE": str(key)}, clear=False):
                os.environ.pop("VIRA_MASTER_KEY", None)
                self.assertEqual(doctor.check_master_key().status, "warn")
                key.write_bytes(b"x" * 44)
                self.assertEqual(doctor.check_master_key().status, "ok")
                key.write_bytes(b"")
                self.assertEqual(doctor.check_master_key().status, "fail")

    def test_master_key_env_override(self):
        with mock.patch.dict(os.environ, {"VIRA_MASTER_KEY": "a-secret"}, clear=False):
            self.assertEqual(doctor.check_master_key().status, "ok")

    def test_database_writable(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = {"auth": {"database_url": f"sqlite:///{tmp}/vira.sqlite3"}}
            check = doctor.check_database(config)
            self.assertEqual(check.status, "ok", check.detail)

    def test_config_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("llm:\n  default_model: test\n", encoding="utf-8")
            self.assertEqual(doctor.check_config(str(path)).status, "ok")
            self.assertEqual(doctor.check_config(str(Path(tmp) / "missing.yaml")).status, "fail")

    def test_config_key_schema(self):
        clean = {"auth": {"https_only": False}, "agents": [{"config": {"anything": 1}}]}
        self.assertEqual(doctor.check_config_keys(clean).status, "ok")

        unknown = doctor.check_config_keys({
            "auth": {"https_only": False, "typo_key": 1},
            "sensors": [{"name": "x", "future_sensor_key": True}],
        })
        self.assertEqual(unknown.status, "warn")
        self.assertIn("auth.typo_key", unknown.detail)

    def test_access_provider_coherence(self):
        self.assertEqual(doctor.check_access({"access": {"provider": "auto"}}).status, "ok")
        self.assertEqual(
            doctor.check_access({"access": {"provider": "cloudflare"}}).status, "warn")
        self.assertEqual(
            doctor.check_access({"access": {"provider": "custom", "public_url": ""}}).status,
            "warn")
        self.assertEqual(
            doctor.check_access({"access": {"provider": "cloudflare",
                                            "cloudflare": {"hostname": "vira.example.com"}}}).status,
            "ok")
        self.assertEqual(
            doctor.check_access({"access": {"provider": "nope"}}).status, "warn")

    def test_notification_provider_coherence(self):
        self.assertEqual(
            doctor.check_notifications({"notifications": {"push_provider": "none"}}).status,
            "ok")
        relay = doctor.check_notifications({"notifications": {"push_provider": "relay"}})
        self.assertEqual(relay.status, "warn")
        self.assertIn("push_relay_url", relay.summary)
        self.assertEqual(
            doctor.check_notifications({"notifications": {
                "push_provider": "relay", "push_relay_url": "https://relay.example",
            }}).status,
            "ok")
        self.assertEqual(
            doctor.check_notifications({"notifications": {"push_provider": "fcm"}}).status,
            "warn")

    def test_tls_cookie_modes(self):
        self.assertEqual(
            doctor.check_tls({"auth": {"https_only": False}}, "http://localhost:8000").status,
            "ok",
        )
        self.assertEqual(
            doctor.check_tls({"auth": {"https_only": True}}, "https://vira.example.com").status,
            "ok",
        )
        http_with_secure_cookie = doctor.check_tls(
            {"auth": {"https_only": True}}, "http://localhost:8000")
        self.assertEqual(http_with_secure_cookie.status, "warn")
        self.assertIn("auth.https_only", http_with_secure_cookie.fix)

        https_with_insecure_cookie = doctor.check_tls(
            {"auth": {"https_only": False}}, "https://vira.example.com")
        self.assertEqual(https_with_insecure_cookie.status, "warn")

        public_https_with_insecure_cookie = doctor.check_tls({
            "auth": {"https_only": False},
            "access": {"cloudflare": {"public_url": "https://vira.example.com"}},
        }, "http://localhost:8000")
        self.assertEqual(public_https_with_insecure_cookie.status, "warn")

    def test_shipped_config_is_local_safe(self):
        import yaml

        config_path = Path(__file__).resolve().parents[3] / "config.yaml"
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        self.assertFalse(config["auth"]["https_only"])
        self.assertEqual(config["access"]["provider"], "auto")
        self.assertIsNone(config["access"]["cloudflare"]["public_url"])
        self.assertIsNone(config["access"]["cloudflare"]["hostname"])
        self.assertEqual(doctor.check_tls(config, "http://localhost:8000").status, "ok")
        self.assertEqual(doctor.check_config_keys(config).status, "ok")
        self.assertEqual(doctor.check_access(config).status, "ok")

    def test_model_check_reports_missing_model(self):
        config = {"llm": {"default_model": "wanted:1b",
                          "models": [{"provider": "ollama", "model": "wanted:1b"}]}}
        with mock.patch("vira.integrations.llm.catalog.list_ollama_models", return_value=[]):
            check = doctor.check_model(config, "http://ollama.test", True)
        self.assertEqual(check.status, "fail")
        self.assertIn("wanted:1b", check.summary)

    def test_model_check_reports_ready(self):
        config = {"llm": {"default_model": "ready:1b",
                          "models": [{"provider": "ollama", "model": "ready:1b", "num_ctx": 8192}]}}
        with mock.patch(
            "vira.integrations.llm.catalog.list_ollama_models",
            return_value=[{"name": "ready:1b"}],
        ), mock.patch(
            "vira.integrations.llm.catalog.show_ollama_model",
            return_value={"model_info": {"general.context_length": 8192}},
        ):
            check = doctor.check_model(config, "http://ollama.test", True)
        self.assertEqual(check.status, "ok", check.detail)
        self.assertIn("8,192", check.detail)

    def test_small_model_warns_about_tool_use(self):
        config = {"llm": {"default_model": "tiny:3b",
                          "models": [{"provider": "ollama", "model": "tiny:3b"}]}}
        with mock.patch(
            "vira.integrations.llm.catalog.list_ollama_models", return_value=[{"name": "tiny:3b"}],
        ), mock.patch(
            "vira.integrations.llm.catalog.show_ollama_model",
            return_value={"details": {"parameter_size": "3.2B"},
                          "model_info": {"llama.context_length": 8192}},
        ):
            check = doctor.check_model(config, "http://ollama.test", True)
        self.assertEqual(check.status, "warn")
        self.assertIn("4B", check.detail)

    def test_doctor_report_shape_without_external_services(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.yaml"
            config.write_text(
                "llm:\n  default_model: test:1b\n"
                "  models:\n    - provider: ollama\n      model: test:1b\n"
                "agents:\n  - name: Chatbot\n    class: ChatAgent\n    enabled: true\n"
                f"auth:\n  database_url: sqlite:///{tmp}/vira.sqlite3\n",
                encoding="utf-8",
            )
            with mock.patch("vira.integrations.llm.catalog.list_ollama_models", side_effect=OSError("offline")):
                report = doctor.run_doctor(str(config), "http://127.0.0.1:9", include_docker=False)
        payload = report.as_dict()
        names = {check["name"] for check in payload["checks"]}
        self.assertTrue({"configuration", "config_keys", "access", "notifications",
                         "ollama", "model", "port", "tls", "chatbot", "database",
                         "master_key"} <= names)
        self.assertTrue(report.failed)  # Ollama is unreachable in this test


if __name__ == "__main__":
    unittest.main()

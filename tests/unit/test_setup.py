"""Per-user setup and provider checks use synthetic credentials and no network."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stepik_solver.application.setup import create_config
from stepik_solver.infrastructure.config import private_text, read_env
from stepik_solver.integrations.llm.groq import MODEL
from stepik_solver.integrations.stepik import APIError


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = self.root / "config/stepik.env"
        self.key = "gsk_" + "OFFLINE_" * 6
        self.model_calls = []
        self.api_calls = []
        case = self
        class Api:
            read_only = False
            def identity(self):
                case.assertTrue(self.read_only)
                case.api_calls.append("GET identity")
                return 42
        self.api_factory = lambda *a: Api()
        def model_factory(**kwargs):
            staged = kwargs["key_file"]
            case.assertEqual(staged.stat().st_mode & 0o777, 0o600)
            case.assertEqual(staged.read_text().strip(), case.key)
            case.model_calls.append({"proxy": kwargs.get("proxy_url")})
            class Model:
                def preflight(self): return {"provider": "groq", "name": MODEL}
            return Model()
        self.model_factory = model_factory

    def setup(self, **kwargs):
        return create_config(self.env, "OWNER_CLIENT", "OWNER_SECRET", 42,
            groq_key=self.key, state_dir=self.root / "state", api_factory=self.api_factory,
            model_factory=self.model_factory, **kwargs)

    def test_new_user_uses_own_keys_direct_https_and_private_portable_paths(self):
        result = self.setup()
        cfg = read_env(self.env)
        self.assertEqual(cfg["LLM_PROVIDER"], "groq")
        self.assertEqual(cfg["DAILY_TARGET"], "25")
        self.assertEqual(cfg["STEPIK_CLIENT_ID"], "OWNER_CLIENT")
        self.assertEqual(cfg["STATE_DIR"], str(self.root / "state"))
        self.assertNotIn("LLM_PROXY_URL", cfg)
        self.assertNotIn(self.key, self.env.read_text())
        self.assertNotIn("/home/admin", self.env.read_text())
        self.assertEqual(Path(cfg["LLM_API_KEY_FILE"]).read_text().strip(), self.key)
        self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.env.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.model_calls, [{"proxy": None}])
        self.assertEqual(result["submissions_sent"], 0)
        self.assertFalse(result["timer_enabled"])
        self.assertEqual(self.api_calls, ["GET identity", "GET identity"])

    def test_rejected_oauth_or_groq_does_not_save_credentials(self):
        def denied(*args): raise APIError("oauth", 401)
        with patch.object(self, "api_factory", denied):
            with self.assertRaises(APIError): self.setup()
        self.assertFalse(self.env.exists())
        def denied_model(**kwargs): raise ValueError("groq_http_401")
        with patch.object(self, "model_factory", denied_model):
            with self.assertRaisesRegex(ValueError, "401"): self.setup()
        self.assertFalse(self.env.exists())
        self.assertFalse((self.env.parent / "groq.key").exists())
        self.assertEqual(list(self.env.parent.glob(".setup-*")), [])

    def test_setup_refuses_existing_credentials_and_wrong_account(self):
        self.setup(); before = self.env.read_bytes()
        with self.assertRaisesRegex(ValueError, "already_exists"): self.setup()
        self.assertEqual(self.env.read_bytes(), before)
        other = self.root / "other/stepik.env"
        with self.assertRaisesRegex(ValueError, "unexpected_oauth_account"):
            create_config(other, "CLIENT", "SECRET", 99, groq_key=self.key,
                api_factory=self.api_factory, model_factory=self.model_factory)
        self.assertFalse(other.exists())

    def test_optional_proxy_is_explicit_and_local_setup_remains_available(self):
        self.setup(proxy_url="http://127.0.0.1:12345", target=10)
        cfg = read_env(self.env)
        self.assertEqual(cfg["LLM_PROXY_URL"], "http://127.0.0.1:12345")
        self.assertEqual(cfg["DAILY_TARGET"], "10")
        other = self.root / "local/stepik.env"
        create_config(other, "CLIENT", "SECRET", 42, provider="local", api_factory=self.api_factory)
        self.assertEqual(read_env(other)["LLM_PROVIDER"], "local")
        self.assertFalse((other.parent / "groq.key").exists())

    def test_check_only_inherits_configured_proxy_and_never_asks_for_key(self):
        from stepik_solver.cli import groq as configure_groq
        self.setup(proxy_url="http://127.0.0.1:12345")
        for extra, expected in [([], "http://127.0.0.1:12345"), (["--proxy-url", ""], None)]:
            with patch("sys.argv", ["stepik_solver.application.credentials.py", "--env-file", str(self.env), "--check-only", *extra]), \
                    patch("stepik_solver.cli.groq.GroqModel") as factory, patch("stepik_solver.cli.groq.getpass.getpass") as prompt, \
                    patch("sys.stdout", new_callable=io.StringIO):
                factory.return_value.preflight.return_value = {"provider": "groq", "name": MODEL}
                before = self.env.read_bytes()
                self.assertEqual(configure_groq.main(), 0)
                self.assertEqual(factory.call_args.kwargs["proxy_url"], expected)
                prompt.assert_not_called()
                self.assertEqual(self.env.read_bytes(), before)

    def test_exclusive_private_publication_never_clobbers_or_follows_symlinks(self):
        path = self.root / "private/file"
        private_text(path, "original", replace=False)
        with self.assertRaises(FileExistsError): private_text(path, "replacement", replace=False)
        self.assertEqual(path.read_text(), "original")
        link = path.parent / "link"; link.symlink_to(path)
        with self.assertRaisesRegex(ValueError, "symlink"): private_text(link, "replacement")
        self.assertEqual(path.read_text(), "original")


if __name__ == "__main__":
    unittest.main()

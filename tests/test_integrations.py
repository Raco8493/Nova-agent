import tempfile
import unittest
from pathlib import Path

from nova.integrations import IntegrationError, IntegrationManager


class IntegrationTests(unittest.TestCase):
    def test_github_paths_are_repository_relative(self):
        valid = [
            "README.md",
            "src/main.py",
            "folder\\nested\\file.txt",
        ]
        for path in valid:
            with self.subTest(path=path):
                self.assertNotIn("..", IntegrationManager.validate_github_path(path))

    def test_github_paths_reject_absolute_and_parent_paths(self):
        invalid = [
            "",
            "/etc/passwd",
            "../outside.txt",
            "src/../../outside.txt",
            "C:\\Windows\\system.ini",
            "folder//file.txt",
        ]
        for path in invalid:
            with self.subTest(path=path):
                with self.assertRaises(IntegrationError):
                    IntegrationManager.validate_github_path(path)

    def test_github_target_repo_requires_owner_and_name(self):
        with tempfile.TemporaryDirectory() as folder:
            manager = IntegrationManager(Path(folder) / "integrations.json")
            for value in ("", "repo", "owner/repo/extra", "../repo"):
                manager.set_setting("github_target_repo", value)
                with self.subTest(value=value):
                    with self.assertRaises(IntegrationError):
                        manager.github_target_repo()
            manager.set_setting("github_target_repo", "owner/private-repo")
            self.assertEqual(manager.github_target_repo(), "owner/private-repo")

    def test_github_device_flow_requests_refreshable_token(self):
        from unittest.mock import patch, Mock

        with tempfile.TemporaryDirectory() as folder:
            manager = IntegrationManager(Path(folder) / "integrations.json")
            response = Mock()
            response.raise_for_status.return_value = None
            response.json.return_value = {
                "device_code": "device-code",
                "user_code": "ABCD-EFGH",
            }
            with patch("nova.integrations.requests.post", return_value=response) as post:
                manager.begin_github_device_flow("client-id")
            requested_scope = post.call_args.kwargs["data"]["scope"]
            self.assertIn("repo", requested_scope.split())
            self.assertIn("read:user", requested_scope.split())
            self.assertIn("offline_access", requested_scope.split())

    def test_settings_persist_without_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Path(folder) / "integrations.json"
            manager = IntegrationManager(settings)
            manager.set_setting("github_target_repo", "owner/repo")
            reloaded = IntegrationManager(settings)
            self.assertEqual(reloaded.get_setting("github_target_repo"), "owner/repo")
            self.assertFalse(settings.read_text(encoding="utf-8").find("access_token") >= 0)


if __name__ == "__main__":
    unittest.main()

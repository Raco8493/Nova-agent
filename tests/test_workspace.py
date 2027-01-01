import tempfile
import unittest
from pathlib import Path

from nova.workspace import Workspace


class WorkspaceTests(unittest.TestCase):
    def test_write_and_read_inside_workspace(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Workspace(folder)
            workspace.write_text("src/main.py", "print('hello')")
            self.assertEqual(workspace.read_text("src/main.py"), "print('hello')")

    def test_reject_parent_traversal(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Workspace(folder)
            with self.assertRaises(ValueError):
                workspace.resolve("../outside.txt")

    def test_list_files(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Workspace(folder)
            workspace.write_text("a.txt", "a")
            self.assertIn("a.txt", workspace.list_files())


if __name__ == "__main__":
    unittest.main()

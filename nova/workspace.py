"""Workspace-scoped file operations. Paths cannot escape the chosen folder."""
from pathlib import Path


class Workspace:
    def __init__(self, root, full_access=False):
        self.full_access = full_access
        self.set_root(root)

    def set_root(self, root):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def resolve(self, relative_path):
        p = Path(relative_path).expanduser()
        if self.full_access and p.is_absolute():
            return p.resolve()
        candidate = (self.root / p).resolve()
        if not self.full_access:
            try:
                candidate.relative_to(self.root)
            except ValueError as exc:
                raise ValueError("Path is outside the selected workspace.") from exc
        return candidate

    def list_files(self, limit=300):
        result = []
        for path in self.root.rglob("*"):
            if any(part in {".git", ".venv", "__pycache__", "node_modules"} for part in path.parts):
                continue
            if path.is_file():
                result.append(str(path.relative_to(self.root)))
                if len(result) >= limit:
                    break
        return result

    def read_text(self, relative_path, max_chars=30000):
        path = self.resolve(relative_path)
        if not path.is_file():
            raise FileNotFoundError(relative_path)
        return path.read_text(encoding="utf-8", errors="replace")[:max_chars]

    def write_text(self, relative_path, content):
        path = self.resolve(relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return str(path)

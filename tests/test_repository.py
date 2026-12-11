"""Repository hygiene: no secrets, no stray files, no references to files that are not in the repository."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "__pycache__", ".venv", "node_modules"}
TEXT_SUFFIXES = {".md", ".py", ".yaml", ".yml", ".json", ".sql", ".txt", ".html", ".css", ".js", ".example", ""}


# Working documents that live on the owner's machine but are not part of the repository (they are excluded in .git/info/exclude).
# The names are written in pieces so that this file does not contain them. They are skipped here, not scanned.
NOT_IN_REPOSITORY = {"CLAUDE" + ".md"} | {"docs/" + n for n in ("PRD", "ARCHITECTURE", "DESIGN", "ROADMAP", "DECISIONS", "PITFALLS",
                                                              "TEST_PLAN", "GIT_WORKFLOW")}


def repo_files():
    for path in ROOT.rglob("*"):
        relative = path.relative_to(ROOT)
        if (path.is_file() and not (set(relative.parts) & SKIP_DIRS) and path.name not in (".DS_Store", ".env")
                and str(relative).replace(".md", "") not in {n.replace(".md", "") for n in NOT_IN_REPOSITORY}):
            yield path


def text_files():
    for path in repo_files():
        if path.suffix in TEXT_SUFFIXES or path.name.startswith(".env"):
            try:
                yield path, path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue


class SecretTests(unittest.TestCase):
    KEY_PATTERNS = [re.compile(r"sk-[A-Za-z0-9_-]{20,}"), re.compile(r"AIza[0-9A-Za-z_-]{30,}"),
                    re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{24,}")]
    PLACEHOLDERS = ("your-key-here", "xxxx", "placeholder", "<")

    def test_no_key_like_string_in_any_file(self):
        for path, text in text_files():
            for pattern in self.KEY_PATTERNS:
                for match in pattern.finditer(text):
                    if not any(p in match.group(0).lower() for p in self.PLACEHOLDERS):
                        self.fail(f"possible secret in {path.relative_to(ROOT)}: {match.group(0)[:12]}...")

    def test_a_local_dotenv_is_ignored_by_git_and_never_scanned_or_shipped(self):
        """A local .env holds the owner's key for live runs. It must stay out of git; it is never read by these tests."""
        lines = [l.strip() for l in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()]
        self.assertIn(".env", lines)
        self.assertNotIn(".env", {p.name for p in repo_files()})

    def test_env_example_has_only_placeholders(self):
        path = ROOT / ".env.example"
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    value = line.split("=", 1)[1].strip()
                    self.assertTrue(value == "" or "your-key-here" in value, line)

    def test_gitignore_covers_secrets_and_build_files(self):
        text = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for entry in (".env", "__pycache__", "*.db", ".DS_Store"):
            self.assertIn(entry, text, entry)


class HygieneTests(unittest.TestCase):
    # Names of working documents that are not part of the repository, written in pieces so this file does not contain them.
    LOCAL_ONLY = sorted(NOT_IN_REPOSITORY)

    def test_no_committed_file_refers_to_a_local_only_document(self):
        for path, text in text_files():
            if path.name == "test_repository.py":
                continue
            for name in self.LOCAL_ONLY:
                self.assertNotIn(name, text, f"{path.relative_to(ROOT)} refers to {name}")

    def test_the_tests_directory_has_no_stray_files(self):
        for path in (ROOT / "tests").iterdir():
            if path.name in ("__pycache__", ".DS_Store"):
                continue
            self.assertTrue(path.name.startswith("test_") and path.suffix == ".py" or path.name == "__init__.py", path.name)

    def test_python_files_avoid_syntax_newer_than_3_9(self):
        """The owner runs Python 3.9: no match statements, no `X | Y` annotations, no except*."""
        for path in repo_files():
            if path.suffix == ".py" and path.name != "test_repository.py":
                text = path.read_text(encoding="utf-8")
                self.assertIsNone(re.search(r"^\s*match\s+\w+.*:\s*$", text, re.M), f"{path.name}: match statement")
                self.assertIsNone(re.search(r"except\s*\*", text), f"{path.name}: except*")
                self.assertIsNone(re.search(r"def .*->\s*\w+\s*\|\s*\w+", text), f"{path.name}: union annotation")


if __name__ == "__main__":
    unittest.main()

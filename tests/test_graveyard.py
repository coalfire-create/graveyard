import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from graveyard import cli  # noqa: E402
from graveyard.index import def_name  # noqa: E402


def git(repo, *args, date="2024-01-01T00:00:00"):
    env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date, "GIT_AUTHOR_NAME": "t",
           "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


def commit(repo, files: dict, msg, date):
    for name, text in files.items():
        p = repo / name
        if text is None:
            p.unlink()
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg, date=date)


def run(repo, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = cli.main(["-C", str(repo), *args])
    return code, out.getvalue()


class Patterns(unittest.TestCase):
    def test_languages(self):
        self.assertEqual(def_name("a.py", "    async def fetch(x):"), "fetch")
        self.assertEqual(def_name("a.ts", "export async function load() {"), "load")
        self.assertEqual(def_name("a.js", "const handler = (req) => {"), "handler")
        self.assertEqual(def_name("a.go", "func (s *Server) Close() error {"), "Close")
        self.assertEqual(def_name("a.rs", "pub(crate) fn parse(x: &str) {"), "parse")
        self.assertEqual(def_name("a.rb", "  def valid?"), "valid?")
        self.assertIsNone(def_name("a.md", "def nope():"))
        self.assertIsNone(def_name("a.py", "def __init__(self):"))


class History(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = Path(tempfile.mkdtemp())
        r = cls.repo
        git(r, "init", "-q")
        commit(r, {"app.py": "def keep():\n    pass\n\ndef load_yaml(p):\n    return yaml.load(p)\n\ndef renamed_later():\n    pass\n"},
               "first", "2020-01-01T00:00:00")
        commit(r, {"app.py": "def keep(x):\n    pass\n\ndef load_yaml(p):\n    return yaml.load(p)\n\ndef renamed_later():\n    pass\n"},
               "edit keep's signature", "2020-06-01T00:00:00")
        commit(r, {"app.py": "def keep(x):\n    pass\n\ndef renamed_later():\n    pass\n"},
               "Remove YAML loader (#42)\n\nyaml.load is unsafe on untrusted input; use JSON instead.", "2022-01-01T00:00:00")
        commit(r, {"app.py": "def keep(x):\n    pass\n", "util.py": "def renamed_later():\n    pass\n"},
               "move helper to util", "2022-02-01T00:00:00")
        commit(r, {"util.py": None}, "drop util module", "2023-01-01T00:00:00")
        assert run(r, "index")[0] == 0

    def test_deleted_found_with_reason_and_lifetime(self):
        code, out = run(self.repo, "why", "load_yaml")
        self.assertEqual(code, 0)
        self.assertIn("died 2022-01-01", out)
        self.assertIn("alive 2.0 years", out)
        self.assertIn("unsafe on untrusted input", out)
        self.assertIn("return yaml.load(p)", out)

    def test_edits_and_moves_are_not_deaths(self):
        self.assertEqual(run(self.repo, "why", "keep")[0], 1)
        code, out = run(self.repo, "why", "renamed_later")           # moved in 2022, deleted with util.py in 2023
        self.assertEqual(code, 0)
        self.assertEqual(out.count("⚰"), 1)
        self.assertIn("drop util module", out)

    def test_search_matches_commit_message(self):
        code, out = run(self.repo, "search", "unsafe")
        self.assertEqual(code, 0)
        self.assertIn("load_yaml", out)

    def test_stats(self):
        code, out = run(self.repo, "stats")
        self.assertIn("2 functions and classes buried", out)


if __name__ == "__main__":
    unittest.main()

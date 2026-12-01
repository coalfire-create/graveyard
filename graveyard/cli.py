"""graveyard - search the code your project deleted, and find out why.

  graveyard index                 read the git history once (stored in .git/graveyard.db)
  graveyard search "yaml loader"  deleted functions/classes whose name, code or commit message match
  graveyard why parse_config      when it was born, when and why it died, and the code it had
  graveyard stats                 the shortest lives, the biggest funerals, the ones that came back
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import __version__
from .index import build


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True).stdout.strip()


def repo_root(start: str) -> Path:
    r = git(Path(start), "rev-parse", "--show-toplevel")
    if not r:
        sys.exit("graveyard: not inside a git repository")
    return Path(r)


def db_path(repo: Path) -> Path:
    return Path(git(repo, "rev-parse", "--absolute-git-dir")) / "graveyard.db"


def web_base(repo: Path) -> str | None:
    url = git(repo, "remote", "get-url", "origin")
    m = re.match(r"(?:https://|git@)(github\.com|gitlab\.com)[/:]([^/]+/[^/.]+?)(?:\.git)?$", url)
    return f"https://{m.group(1)}/{m.group(2)}" if m else None


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))       # Python < 3.11 rejects 'Z'


def lifetime(born: str | None, died: str) -> str:
    if not born:
        return "since before the history starts"
    sec = (_dt(died) - _dt(born)).total_seconds()
    if sec < 3600:
        return f"{max(1, round(sec / 60))} minutes"
    if sec < 86400:
        return f"{round(sec / 3600)} hours"
    d = sec / 86400
    return f"{d:.0f} days" if d < 365 else f"{d / 365:.1f} years"


def connect(repo: Path) -> sqlite3.Connection:
    p = db_path(repo)
    if not p.exists():
        sys.exit("graveyard: no index yet. Run `graveyard index` first.")
    con = sqlite3.connect(p)
    con.row_factory = sqlite3.Row
    return con


def show(r: sqlite3.Row, base: str | None, code: bool = False) -> str:
    link = ""
    if base:
        link = f"\n    {base}/pull/{r['pr']}" if r["pr"] else f"\n    {base}/commit/{r['died_commit'][:12]}"
    out = (f"⚰ {r['name']}  ({r['path']})  died {r['died'][:10]}, alive {lifetime(r['born'], r['died'])}"
           f"{'  · came back later' if r['revived'] else ''}\n    {r['subject']}  — {r['died_by']}, {r['died_commit'][:9]}{link}")
    if code and r["code"]:
        out += "\n\n" + "\n".join("    │ " + l for l in r["code"].splitlines()[:25])
    if code and r["body"]:
        out += "\n\n    Why (commit message):\n" + "\n".join("    " + l for l in r["body"].splitlines()[:15])
    return out


def cmd_search(repo: Path, query: str, n: int) -> int:
    con = connect(repo)
    base = web_base(repo)
    try:
        terms = " OR ".join('"' + t.replace('"', "") + '"*' for t in query.split())
        rows = con.execute("SELECT * FROM tomb WHERE tomb MATCH ? ORDER BY bm25(tomb, 10, 2, 0, 0, 0, 4, 2, 0, 1) LIMIT ?",
                           (terms, n)).fetchall()
    except sqlite3.OperationalError:
        like = f"%{query}%"
        rows = con.execute("SELECT * FROM tomb WHERE name LIKE ? OR code LIKE ? OR subject LIKE ? OR body LIKE ? "
                           "ORDER BY died DESC LIMIT ?", (like, like, like, like, n)).fetchall()
    if not rows:
        print(f"Nothing buried matches {query!r}.")
        return 1
    print("\n\n".join(show(r, base) for r in rows))
    return 0


def cmd_why(repo: Path, name: str) -> int:
    con = connect(repo)
    rows = con.execute("SELECT * FROM tomb WHERE name = ? ORDER BY died DESC", (name,)).fetchall()
    if not rows:
        print(f"No deleted function or class called {name!r}. Try `graveyard search {name}`.")
        return 1
    base = web_base(repo)
    print("\n\n".join(show(r, base, code=True) for r in rows))
    return 0


def cmd_stats(repo: Path) -> int:
    con = connect(repo)
    base = web_base(repo)
    total = con.execute("SELECT count(*) FROM tomb").fetchone()[0]
    print(f"{total} functions and classes buried in this history.\n")
    print("Shortest lives:")
    rows = [r for r in con.execute("SELECT * FROM tomb WHERE born IS NOT NULL").fetchall()]
    rows.sort(key=lambda r: _dt(r["died"]) - _dt(r["born"]))
    for r in rows[:5]:
        print("  " + show(r, base).replace("\n", "\n  "))
    print("\nBiggest funerals (most definitions removed in one commit):")
    for r in con.execute("SELECT died_commit, died, subject, count(*) c FROM tomb GROUP BY died_commit ORDER BY c DESC LIMIT 5"):
        print(f"  {r['c']:>4}  {r['died'][:10]}  {r['subject'][:80]}")
    print("\nCame back from the dead:")
    for r in con.execute("SELECT * FROM tomb WHERE revived = 1 ORDER BY died DESC LIMIT 5"):
        print("  " + show(r, base).replace("\n", "\n  "))
    return 0


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="graveyard", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"graveyard {__version__}")
    ap.add_argument("-C", dest="repo", default=".", help="repository (default: current folder)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("index")
    i.add_argument("--since", help="only history after this date, e.g. 2020-01-01")
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("-n", type=int, default=10)
    w = sub.add_parser("why")
    w.add_argument("name")
    sub.add_parser("stats")
    a = ap.parse_args(argv)
    repo = repo_root(a.repo)
    if a.cmd == "index":
        n = build(repo, db_path(repo), a.since,
                  progress=lambda k: print(f"\r  {k} commits read", end="", file=sys.stderr, flush=True))
        print(f"\r{n} deleted functions and classes indexed in {db_path(repo)}" + " " * 10)
        return 0
    return {"search": lambda: cmd_search(repo, a.query, a.n), "why": lambda: cmd_why(repo, a.name),
            "stats": lambda: cmd_stats(repo)}[a.cmd]()


if __name__ == "__main__":
    sys.exit(main())

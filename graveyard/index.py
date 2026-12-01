"""Walk git history newest-to-oldest and record every function or class that was deleted for good.

A definition counts as deleted in a commit when its line is removed and the same name is not added back
anywhere in that commit (otherwise it was edited or moved). Walking backwards, the commit that later added
it gives its birth date, so every tombstone has a lifetime.
"""
from __future__ import annotations

import re
import sqlite3
import subprocess
from dataclasses import dataclass
from pathlib import Path

DEF_PATTERNS = {
    ".py": [r"^\s*(?:async\s+)?def\s+(\w+)", r"^\s*class\s+(\w+)"],
    ".js": [r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)", r"^\s*(?:export\s+)?class\s+(\w+)",
            r"^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*=>|\w+\s*=>)"],
    ".go": [r"^func\s+(?:\([^)]*\)\s*)?(\w+)", r"^type\s+(\w+)\s+(?:struct|interface)"],
    ".rs": [r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:const\s+)?(?:unsafe\s+)?fn\s+(\w+)",
            r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait)\s+(\w+)"],
    ".rb": [r"^\s*def\s+(?:self\.)?(\w+[?!]?)", r"^\s*(?:class|module)\s+(\w+)"],
    ".java": [r"^\s*(?:public|protected|private|static|final|abstract|synchronized|\s)+[\w<>\[\],\s]+\s+(\w+)\s*\([^;]*$",
              r"^\s*(?:public\s+|private\s+|protected\s+)?(?:abstract\s+|final\s+)?(?:class|interface|enum|record)\s+(\w+)"],
    ".kt": [r"^\s*(?:\w+\s+)*fun\s+(?:<[^>]+>\s*)?(?:\w+\.)?(\w+)", r"^\s*(?:\w+\s+)*(?:class|interface|object)\s+(\w+)"],
}
for ext in (".jsx", ".ts", ".tsx", ".mjs", ".cjs"):
    DEF_PATTERNS[ext] = DEF_PATTERNS[".js"]
COMPILED = {e: [re.compile(p) for p in ps] for e, ps in DEF_PATTERNS.items()}
SKIP_NAMES = {"__init__", "main", "test", "setUp", "tearDown", "constructor", "init", "new", "default", "toString",
              "if", "for", "while", "return", "switch", "catch"}
PR_REF = re.compile(r"(?:\(#(\d+)\)|Merge pull request #(\d+)|pull request #(\d+))")
SEP = "\x1eGY"
START = re.compile(r"^\x1eGY[0-9a-f]{40}\x00")


def def_name(path: str, line: str) -> str | None:
    pats = COMPILED.get(Path(path).suffix.lower())
    if not pats:
        return None
    for rx in pats:
        m = rx.match(line)
        if m and m.group(1) not in SKIP_NAMES:
            return m.group(1)
    return None


@dataclass
class Tomb:
    name: str
    path: str
    died_commit: str
    died: str
    died_by: str
    subject: str
    body: str
    pr: str | None
    code: str
    born_commit: str | None = None
    born: str | None = None
    revived: bool = False


def _commits(repo: Path, since: str | None):
    cmd = ["git", "-C", str(repo), "log", "--no-merges", "-p", "-M", "--unified=0", "--no-color", "--no-ext-diff",
           f"--format={SEP}%H%x00%cI%x00%an%x00%s%x00%b%x00"]
    if since:
        cmd.append(f"--since={since}")
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    buf = []
    for line in p.stdout:
        if START.match(line) and buf:
            yield "".join(buf)
            buf = []
        buf.append(line)
    if buf:
        yield "".join(buf)
    p.wait()


def _parse_commit(chunk: str):
    """-> sha, date, author, subject, body, removed {(old_path, name): code}, added {(new_path, name)}"""
    head, _, diff = chunk[len(SEP):].partition("\x00\n")
    parts = head.split("\x00")
    sha, date, author, subject = parts[0], parts[1], parts[2], parts[3]
    body = parts[4] if len(parts) > 4 else ""
    removed: dict[tuple[str, str], list[str]] = {}
    added: set[tuple[str, str]] = set()
    old = new = None
    block: list[str] | None = None
    for line in diff.splitlines():
        if line.startswith("diff --git"):
            m = re.match(r"diff --git a/(.*?) b/(.*)$", line)
            old, new = (m.group(1), m.group(2)) if m else (None, None)
            block = None
        elif line.startswith("--- ") or line.startswith("+++ "):
            continue                       # paths already known from the diff --git line (also for deletions)
        elif line.startswith("@@"):
            block = None
        elif line.startswith("-") and old:
            n = def_name(old, line[1:])
            if n:
                block = removed.setdefault((old, n), [])
            if block is not None and len(block) < 40:
                block.append(line[1:])
        elif line.startswith("+") and new:
            n = def_name(new, line[1:])
            if n:
                added.add((new, n))
            block = None
    return sha, date, author, subject, body, removed, added


def build(repo: Path, db: Path, since: str | None = None, progress=None) -> int:
    if db.exists():
        db.unlink()
    con = sqlite3.connect(db)
    try:
        con.execute("CREATE VIRTUAL TABLE tomb USING fts5(name, path, died_commit UNINDEXED, died UNINDEXED, "
                    "died_by UNINDEXED, subject, body, pr UNINDEXED, code, born_commit UNINDEXED, born UNINDEXED, revived UNINDEXED)")
    except sqlite3.OperationalError:     # no FTS5: plain table, LIKE search
        con.execute("CREATE TABLE tomb (name, path, died_commit, died, died_by, subject, body, pr, code, born_commit, born, revived)")
    pending: dict[tuple[str, str], list[int]] = {}
    later_added: set[tuple[str, str]] = set()     # added in a newer commit than the one being read
    tombs: list[Tomb] = []
    n = 0
    for chunk in _commits(repo, since):
        n += 1
        sha, date, author, subject, body, removed, added = _parse_commit(chunk)
        for key in added:                  # births of definitions that a newer commit removed
            for idx in pending.pop(key, []):
                tombs[idx].born_commit, tombs[idx].born = sha, date
        added_names = {nm for _, nm in added}
        for (path, name), code in removed.items():
            if name in added_names:    # edited in place or moved elsewhere in the same commit
                continue
            m = PR_REF.search(subject + " " + body)
            pr = next((g for g in m.groups() if g), None) if m else None
            tombs.append(Tomb(name, path, sha, date, author, subject, body.strip()[:2000], pr, "\n".join(code),
                              revived=(path, name) in later_added))
            pending.setdefault((path, name), []).append(len(tombs) - 1)
        later_added |= added
        if progress and n % 500 == 0:
            progress(n)
    con.executemany("INSERT INTO tomb VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    [(t.name, t.path, t.died_commit, t.died, t.died_by, t.subject, t.body, t.pr, t.code, t.born_commit, t.born,
                      int(t.revived))
                     for t in tombs])
    con.commit()
    con.close()
    return len(tombs)

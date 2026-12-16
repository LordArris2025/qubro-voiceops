#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Pre-submission checker for the Twilio Voice AI Hackathon (Track 1). Standard library only.

    python3 -I tools/submission_check.py            # files only (works offline)
    python3 -I tools/submission_check.py --online   # also GitHub, YouTube and the live service

It only reads. It never pushes, edits files or places a call. It prints PASS, FAIL, WARN or MANUAL
for each item and gives NO score: the rules judge with a panel, so a number from a script would be made up.
FAIL means "an item the rules or the repository itself require is missing"; the exit code is then 1.
MANUAL means "a script cannot see this, check it by hand".
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

# 25 Jan 2027 5:00 pm PT (PST, UTC-8) = 26 Jan 2027 01:00 UTC = 26 Jan 09:00 Malaysia time
DEADLINE_UTC = dt.datetime(2027, 1, 26, 1, 0, tzinfo=dt.timezone.utc)
JUDGING_END_UTC = dt.datetime(2027, 2, 16, 23, 59, tzinfo=dt.timezone.utc)

SKIP_DIRS = {".git", "venv", ".venv", "__pycache__", ".pytest_cache", "node_modules"}
TEXT_EXT = {".py", ".md", ".txt", ".json", ".yml", ".yaml", ".toml", ".html", ".js", ".css", ".sh", ".example", ".cfg", ".ini"}
MAX_TEXT = 1_500_000
TOP_LINES = 20
README_MIN_BYTES = 5 * 1024
DOC_MIN_BYTES = 500
REQUIRED_DOCS = ("JUDGES.md", "docs/ARCHITECTURE.md", "docs/USER_GUIDE.md", "docs/API.md", "PRIVACY.md")

YOUTUBE_RX = re.compile(r"https?://(?:www\.)?(?:youtu\.be/|youtube\.com/(?:watch\?v=|shorts/|embed/))([A-Za-z0-9_-]{11})\b")
LIVE_RX = re.compile(r"https?://[a-z0-9-]+\.(?:onrender\.com|fly\.dev|railway\.app|herokuapp\.com|vercel\.app|netlify\.app|run\.app)\b[^\s)>\"']*", re.I)
PHONE_RX = re.compile(r"\+\d{1,3}[ -]?\(?\d{2,4}\)?[ -]?\d{3}[ -]?\d{4}\b")
PLACEHOLDER_RX = re.compile(r"\bADD_[A-Z0-9_]+|\b[A-Z0-9_]*_HERE\b|\bYOUR_[A-Z0-9_]+|\b(?:TODO|TBD|CHANGEME)\b|coming soon|[xX]{6,}", re.I)
SECRET_RXS = (
    ("Twilio account SID", re.compile(r"\bAC[0-9a-f]{32}\b")),
    ("Twilio API key SID", re.compile(r"\bSK[0-9a-f]{32}\b")),
    ("32-hex value assigned to a token or secret", re.compile(r"(?i)(?:auth[_-]?token|secret|signing)[\w\"']{0,12}\s*[:=]\s*[\"']?[0-9a-f]{32}\b")),
    ("sk- style API key", re.compile(r"\bsk-[A-Za-z0-9_-]{24,}")),
    ("GitHub token", re.compile(r"\b(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}")),
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)
FORBIDDEN_FILES = (".env", "key.json")


class Res:
    def __init__(self, status: str, title: str, detail: str = ""):
        self.status, self.title, self.detail = status, title, detail


def read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def git(root: Path, *args: str) -> str | None:
    """Output of a git command in root, or None when root is not a git repository or git is missing."""
    try:
        p = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout if p.returncode == 0 else None


def tracked_files(root: Path) -> list[str] | None:
    out = git(root, "ls-files")
    return None if out is None else sorted(x for x in out.splitlines() if (root / x).is_file())


def remote_slug(root: Path) -> str | None:
    url = (git(root, "remote", "get-url", "origin") or "").strip()
    m = re.search(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?$", url)
    return m.group(1) if m else None


def files_of(root: Path) -> list[str]:
    out = []
    for p in root.rglob("*"):
        if p.is_file() and not (set(p.relative_to(root).parts) & SKIP_DIRS):
            out.append(p.relative_to(root).as_posix())
    return sorted(out)


def check_files(root: Path) -> list[Res]:
    R: list[Res] = []
    readme = read(root / "README.md")
    top = "\n".join(readme.splitlines()[:TOP_LINES])

    lic = read(root / "LICENSE")
    R.append(Res("PASS" if "GNU AFFERO GENERAL PUBLIC LICENSE" in lic.upper() else "FAIL",
                 "LICENSE file is the AGPL (open-source licence required by the rules)"))
    size = len(readme.encode("utf-8"))
    R.append(Res("PASS" if size >= README_MIN_BYTES else "FAIL", f"README.md present and at least {README_MIN_BYTES // 1024} KB", f"{size} bytes"))

    m = YOUTUBE_RX.search(top)
    R.append(Res("PASS" if m else "FAIL", f"README first {TOP_LINES} lines carry a real YouTube link", "" if m else "none found (a placeholder does not count)"))
    m = LIVE_RX.search(top)
    R.append(Res("PASS" if m else "FAIL", f"README first {TOP_LINES} lines carry the live service link", "" if m else "none found"))
    R.append(Res("PASS" if PHONE_RX.search(top) else "FAIL", f"README first {TOP_LINES} lines carry the phone number for judges (with country code)"))
    R.append(Res("PASS" if re.search(r"conversation\s*relay", readme, re.I) else "FAIL", "README names Twilio Conversation Relay"))
    R.append(Res("PASS" if re.search(r"track\s*1", readme, re.I) else "FAIL", "README names the track (Track 1)"))

    bad = []
    for d in REQUIRED_DOCS:
        p = root / d
        if not p.is_file() or p.stat().st_size < DOC_MIN_BYTES:
            bad.append(d)
    R.append(Res("FAIL" if bad else "PASS", "judge and documentation files present and not stubs", ", ".join(bad)))

    tracked = tracked_files(root)
    fl = tracked if tracked is not None else files_of(root)   # in a git folder only what git would publish counts
    ph = []
    for rel in fl:
        if rel.lower().endswith(".md") and (root / rel).stat().st_size <= MAX_TEXT:
            for line_no, line in enumerate(read(root / rel).splitlines(), 1):
                if PLACEHOLDER_RX.search(line):
                    ph.append(f"{rel}:{line_no}")
    R.append(Res("FAIL" if ph else "PASS", "no placeholder text in the markdown files", ", ".join(ph[:8])))

    secret, forbidden = [], []
    for rel in fl:
        if Path(rel).name in FORBIDDEN_FILES:
            forbidden.append(rel)
        p = root / rel
        if Path(rel).suffix.lower() in TEXT_EXT and p.stat().st_size <= MAX_TEXT:
            t = read(p)
            for kind, rx in SECRET_RXS:
                if rx.search(t):
                    secret.append(f"{rel} ({kind})")   # never print the value itself
    where = "tracked by git" if tracked is not None else "in the folder"
    local = [f for f in files_of(root) if Path(f).name in FORBIDDEN_FILES and f not in forbidden] if tracked is not None else []
    note = ("" if not local else "present locally but not tracked by git (fine): " + ", ".join(local))
    R.append(Res("FAIL" if forbidden else "PASS", f"no .env or key.json file {where}", ", ".join(forbidden) or note))
    R.append(Res("FAIL" if secret else "PASS", "no key, token or private key in any text file", "; ".join(secret[:6])))

    ver = read(root / "VERSION").strip()
    m1 = re.search(r"Version v(\d+)", readme)
    m2 = re.search(r"^## v(\d+)\b", read(root / "CHANGELOG.md"), re.M)
    ok = bool(ver.isdigit() and m1 and m2 and m1.group(1) == ver == m2.group(1))
    R.append(Res("PASS" if ok else "FAIL", "VERSION, README and top of CHANGELOG agree",
                 f"VERSION={ver or '?'} README={'v' + m1.group(1) if m1 else '?'} CHANGELOG={'v' + m2.group(1) if m2 else '?'}"))
    R.append(Res("PASS" if (root / ".github" / "workflows").is_dir() else "WARN", "automated checks (CI) workflow present"))
    return R


def http_get(url: str, timeout: int = 20) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "submission-check/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read(500_000).decode("utf-8", "ignore")


def check_online(root: Path, get=http_get, slug: str | None = None) -> list[Res]:
    R: list[Res] = []
    readme = read(root / "README.md")
    top = "\n".join(readme.splitlines()[:TOP_LINES])
    ver = read(root / "VERSION").strip()
    if slug is None:
        repo_m = re.search(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", readme + read(root / "JUDGES.md"))
        slug = repo_m.group(1).removesuffix(".git") if repo_m else remote_slug(root)
    if slug:
        try:
            st, body = get(f"https://api.github.com/repos/{slug}")
            j = json.loads(body)
            R.append(Res("PASS" if j.get("private") is False else "FAIL", "GitHub repository is public", slug))
            spdx = (j.get("license") or {}).get("spdx_id", "none")
            R.append(Res("PASS" if spdx.startswith("AGPL-3.0") else "FAIL", "GitHub About shows the open-source licence", f"detected: {spdx}"))
            R.append(Res("PASS" if j.get("homepage") else "WARN", "GitHub About has the website link", j.get("homepage") or "empty (optional)"))
            st, body = get(f"https://raw.githubusercontent.com/{slug}/{j.get('default_branch', 'main')}/VERSION")
            pushed = body.strip()
            R.append(Res("PASS" if pushed == ver else "FAIL", "version on GitHub equals this folder", f"GitHub={pushed} folder={ver}"))
        except Exception as e:  # noqa: BLE001
            R.append(Res("WARN", "GitHub checks could not run", f"{type(e).__name__}: {str(e)[:90]}"))
    else:
        R.append(Res("WARN", "GitHub repository unknown", "no git remote and no address in README; pass --repo owner/name"))

    m = YOUTUBE_RX.search(top)
    if m:
        try:
            get("https://www.youtube.com/oembed?format=json&url=https://youtu.be/" + m.group(1))
            R.append(Res("PASS", "the video link opens on YouTube", "this cannot tell public from unlisted, see MANUAL list"))
        except urllib.error.HTTPError as e:
            R.append(Res("FAIL", "the video link opens on YouTube", f"HTTP {e.code}: private, deleted or wrong id"))
        except Exception as e:  # noqa: BLE001
            R.append(Res("WARN", "YouTube check could not run", f"{type(e).__name__}"))

    m = LIVE_RX.search(top)
    if m:
        base = re.match(r"https?://[^/]+", m.group(0)).group(0)
        try:
            st, body = get(base + "/health", timeout=75)
            j = json.loads(body)
            R.append(Res("PASS" if j.get("status") == "ok" else "FAIL", "live service answers /health", f"status={j.get('status')}"))
            lv = str(j.get("version"))
            R.append(Res("PASS" if lv == ver else "WARN", "live service runs this version", f"live={lv} folder={ver}" + ("" if lv == ver else " (Render may still be deploying)")))
            R.append(Res("PASS" if j.get("phone_configured") else "WARN", "live service has the phone settings configured"))
        except Exception as e:  # noqa: BLE001
            R.append(Res("FAIL", "live service answers /health", f"{type(e).__name__}: the free host may be asleep; open the console, wait a minute, run again"))
    return R


MANUAL = (
    "YouTube Studio: video Visibility is Public (unlisted and private are rejected), length under 3 minutes.",
    "Video shows the project working, has no phone number, no third-party trademark and no copyrighted music.",
    "Devpost public text has no phone number; the number is only in the judges-only fields.",
    "Devpost: Built With lists Twilio Conversation Relay; one track chosen; every required field filled.",
    "Call limits versus the rule 'free of charge and without restriction to judges until 16 Feb': you decide what is fair.",
    "Twilio balance, Render plan and UptimeRobot are all still running until 16 Feb.",
    "Render environment still has META_MODEL=muse-spark-1.2 (this script cannot read it).",
)


def show(title: str, rs: list[Res]) -> int:
    icon = {"PASS": "[ OK ]", "FAIL": "[FAIL]", "WARN": "[WARN]"}
    print(f"\n=== {title}")
    n = 0
    for r in rs:
        print(f"{icon[r.status]} {r.title}" + (f"\n         -> {r.detail}" if r.detail else ""))
        n += r.status == "FAIL"
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", nargs="?", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--repo", help="GitHub owner/name for the online checks (default: the git remote)")
    ap.add_argument("--online", action="store_true", help="also check GitHub, YouTube and the live service")
    a = ap.parse_args(argv)
    root = Path(a.folder).expanduser().resolve()
    now = dt.datetime.now(dt.timezone.utc)
    left = DEADLINE_UTC - now
    if left.total_seconds() > 0:
        d, h = left.days, left.seconds // 3600
        print(f"Submission deadline 25 Jan 2027 5pm PT (= 26 Jan 09:00 Malaysia): {d} days {h} h left")
    else:
        print("DEADLINE PASSED: do not change the repository, the video or the Devpost form.")
    print(f"Judging period ends 16 Feb 2027: the service must stay up until then ({max((JUDGING_END_UTC - now).days, 0)} days left).")
    print(f"Folder: {root}")
    fails = show("FILES (what the rules and the repository require)", check_files(root))
    if a.online:
        fails += show("ONLINE (what a judge would open)", check_online(root, slug=a.repo))
    else:
        print("\n(Online checks skipped. Add --online to check GitHub, YouTube and the live service.)")
    print("\n=== MANUAL (a script cannot see these; check by hand)")
    for m in MANUAL:
        print("[ ?? ] " + m)
    print("\nRESULT:", "no FAIL" if fails == 0 else f"{fails} item(s) FAIL")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())

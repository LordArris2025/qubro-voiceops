# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 Hasrizal Husin
"""Tests for tools/submission_check.py. Run: python -m pytest -q tools/test_submission_check.py (kept apart from tests/, which holds the 116 service tests)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import urllib.error
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("submission_check", Path(__file__).resolve().parent / "submission_check.py")
sc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sc)

GOOD_README = (
    "# Demo\n\nCall: +1 425 555 0100 · https://demo.onrender.com · https://youtu.be/abcdefghijk\n\n"
    "Track 1. Uses Twilio Conversation Relay.\n\nVersion v7\n\n" + ("Plain filler sentence for size. " * 250)
)


def make_repo(tmp: Path, readme: str = GOOD_README) -> Path:
    (tmp / "docs").mkdir()
    (tmp / ".github" / "workflows").mkdir(parents=True)
    (tmp / "README.md").write_text(readme)
    (tmp / "LICENSE").write_text("GNU AFFERO GENERAL PUBLIC LICENSE\nVersion 3\n")
    (tmp / "VERSION").write_text("7\n")
    (tmp / "CHANGELOG.md").write_text("# Changelog\n\n## v7 - 2026-12-16\n\ntext\n")
    for d in sc.REQUIRED_DOCS:
        (tmp / d).write_text("word " * 130)
    return tmp


def status(rs, needle):
    return [r.status for r in rs if needle in r.title][0]


def test_good_repo_has_no_fail(tmp_path):
    rs = sc.check_files(make_repo(tmp_path))
    assert [r.title for r in rs if r.status == "FAIL"] == []


def test_placeholder_video_fails(tmp_path):
    rs = sc.check_files(make_repo(tmp_path, GOOD_README.replace("https://youtu.be/abcdefghijk", "ADD_YOUTUBE_URL_HERE")))
    assert status(rs, "YouTube") == "FAIL"
    assert status(rs, "placeholder") == "FAIL"


def test_missing_phone_and_live_link_fail(tmp_path):
    r = GOOD_README.replace("+1 425 555 0100", "").replace("https://demo.onrender.com", "")
    rs = sc.check_files(make_repo(tmp_path, r))
    assert status(rs, "phone number") == "FAIL"
    assert status(rs, "live service link") == "FAIL"


def test_secret_is_found_and_value_is_not_printed(tmp_path):
    make_repo(tmp_path)
    token = "AC" + "0123456789abcdef" * 2
    (tmp_path / "notes.txt").write_text("sid " + token)
    rs = sc.check_files(tmp_path)
    r = [x for x in rs if "key, token" in x.title][0]
    assert r.status == "FAIL" and "notes.txt" in r.detail and token not in r.detail


def test_env_and_key_json_files_fail(tmp_path):
    make_repo(tmp_path)
    (tmp_path / ".env").write_text("A=1")
    assert status(sc.check_files(tmp_path), ".env or key.json") == "FAIL"


def test_version_mismatch_fails(tmp_path):
    make_repo(tmp_path)
    (tmp_path / "VERSION").write_text("8\n")
    assert status(sc.check_files(tmp_path), "VERSION") == "FAIL"


def test_wrong_licence_and_stub_doc_fail(tmp_path):
    make_repo(tmp_path)
    (tmp_path / "LICENSE").write_text("MIT")
    (tmp_path / "docs" / "API.md").write_text("stub")
    rs = sc.check_files(tmp_path)
    assert status(rs, "LICENSE") == "FAIL" and status(rs, "documentation files") == "FAIL"


def fake_get(responses):
    def get(url, timeout=20):
        for key, val in responses.items():
            if key in url:
                if isinstance(val, Exception):
                    raise val
                return 200, val if isinstance(val, str) else json.dumps(val)
        raise AssertionError(url)
    return get


def test_online_all_good(tmp_path):
    make_repo(tmp_path)
    (tmp_path / "JUDGES.md").write_text("repo https://github.com/someone/demo " + "word " * 130)
    get = fake_get({
        "api.github.com": {"private": False, "license": {"spdx_id": "AGPL-3.0"}, "homepage": "https://demo.onrender.com", "default_branch": "main"},
        "raw.githubusercontent": "7\n",
        "youtube.com/oembed": {"title": "t"},
        "/health": {"status": "ok", "version": 7, "phone_configured": True},
    })
    rs = sc.check_online(tmp_path, get)
    assert [r.title for r in rs if r.status in ("FAIL", "WARN")] == []


def test_online_private_repo_wrong_version_and_dead_video(tmp_path):
    make_repo(tmp_path)
    (tmp_path / "JUDGES.md").write_text("repo https://github.com/someone/demo " + "word " * 130)
    get = fake_get({
        "api.github.com": {"private": True, "license": None, "homepage": "", "default_branch": "main"},
        "raw.githubusercontent": "6\n",
        "youtube.com/oembed": urllib.error.HTTPError("u", 404, "nf", {}, None),
        "/health": {"status": "ok", "version": 6, "phone_configured": False},
    })
    rs = sc.check_online(tmp_path, get)
    assert status(rs, "repository is public") == "FAIL"
    assert status(rs, "open-source licence") == "FAIL"
    assert status(rs, "equals this folder") == "FAIL"
    assert status(rs, "video link opens") == "FAIL"
    assert status(rs, "runs this version") == "WARN"


def test_main_exit_codes(tmp_path, capsys):
    make_repo(tmp_path)
    assert sc.main([str(tmp_path)]) == 0
    (tmp_path / "LICENSE").write_text("MIT")
    assert sc.main([str(tmp_path)]) == 1
    assert "no score" not in capsys.readouterr().out.lower()  # the script prints no score


def git_init(path: Path, remote: str | None = None):
    subprocess.run(["git", "-C", str(path), "init", "-q"], check=True)
    if remote:
        subprocess.run(["git", "-C", str(path), "remote", "add", "origin", remote], check=True)


def test_untracked_env_file_is_not_a_fail_but_tracked_one_is(tmp_path):
    make_repo(tmp_path)
    git_init(tmp_path)
    (tmp_path / ".gitignore").write_text(".env\n")
    (tmp_path / ".env").write_text("A=1")
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)   # .env is ignored, so not added
    r = [x for x in sc.check_files(tmp_path) if ".env or key.json" in x.title][0]
    assert r.status == "PASS" and ".env" in r.detail
    subprocess.run(["git", "-C", str(tmp_path), "add", "-f", ".env"], check=True)
    r = [x for x in sc.check_files(tmp_path) if ".env or key.json" in x.title][0]
    assert r.status == "FAIL"


def test_secret_in_untracked_local_file_is_ignored_but_tracked_one_is_found(tmp_path):
    make_repo(tmp_path)
    git_init(tmp_path)
    (tmp_path / ".gitignore").write_text("local.txt\n")
    (tmp_path / "local.txt").write_text("AC" + "0123456789abcdef" * 2)
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    assert status(sc.check_files(tmp_path), "key, token") == "PASS"


def test_slug_is_taken_from_the_git_remote(tmp_path):
    git_init(tmp_path, "https://github.com/someone/demo.git")
    assert sc.remote_slug(tmp_path) == "someone/demo"

"""Offline CLI tests using a temporary index and temporary search roots."""

import os
from datetime import date, datetime, time, timedelta

import pytest

from flitli import cli, config
from flitli.hands import filetree


@pytest.fixture
def root(tmp_path, monkeypatch):
    folder = tmp_path / "Documents"
    folder.mkdir()
    monkeypatch.setattr(filetree, "default_roots", lambda: [folder])
    return folder


def test_search_without_model(root, monkeypatch, capsys):
    def unexpected(*args):
        pytest.fail("Search must not select an AI model")

    monkeypatch.setattr(config.Config, "model_spec", unexpected)
    path = root / "My Resume.PDF"
    path.touch()
    (root / "Resume.txt").touch()
    assert cli.main(["search", "resume MY"]) == 0
    assert capsys.readouterr().out.splitlines() == [str(path)]


def test_folder(root, capsys):
    folder = root / "Project"
    folder.mkdir()
    assert cli.main(["search", "project"]) == 0
    assert capsys.readouterr().out.splitlines() == [str(folder) + os.sep]


def test_wildcard_and_limit(root, capsys):
    for name in ("a.txt", "b.PDF", "c.pdf"):
        (root / name).touch()
    assert cli.main(["search", "*.pdf", "--limit", "1"]) == 0
    assert capsys.readouterr().out.splitlines() == [str(root / "b.PDF")]


def test_refresh_and_no_matches(root, capsys):
    args = ["search", "invoice"]
    assert cli.main(args) == 0
    assert "No matches" in capsys.readouterr().out
    path = root / "Invoice.pdf"
    path.touch()
    assert cli.main(args) == 0
    assert "No matches" in capsys.readouterr().out
    assert cli.main([*args, "--refresh"]) == 0
    assert capsys.readouterr().out.splitlines() == [str(path)]


@pytest.mark.parametrize("limit", ["0", "-1"])
def test_nonpositive_limit(root, limit, capsys):
    assert cli.main(["search", "*", "--limit", limit]) == 2
    assert "--limit" in capsys.readouterr().err


def test_invalid_integer(root, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["search", "*", "--limit", "abc"])
    assert exc.value.code == 2
    assert "--limit" in capsys.readouterr().err


def test_blank_pattern(root, capsys):
    assert cli.main(["search", "   "]) == 2
    assert "pattern" in capsys.readouterr().err


def test_index_error(root, monkeypatch, capsys):
    monkeypatch.setenv("FLITLI_DATA_DIR", str(root / "blocked"))
    (root / "blocked").touch()
    assert cli.main(["search", "*"]) == 1
    assert "local index" in capsys.readouterr().err


def _dated(path, day):
    path.write_bytes(b"demo")
    stamp = datetime.combine(day, time(12)).timestamp()
    os.utime(path, (stamp, stamp))
    return str(path)


def test_search_filters_and_single_refresh(root, monkeypatch, capsys):
    path = _dated(root / "Bill.PDF", date.today() - timedelta(days=1))
    _dated(root / "Bill.txt", date.today() - timedelta(days=1))

    scans = 0
    real_scan = filetree._scan_dir

    def spy_scan(folder, remaining=None):
        nonlocal scans
        scans += 1
        return real_scan(folder, remaining)

    monkeypatch.setattr(filetree, "_scan_dir", spy_scan)
    assert cli.main(["search", "--refresh", "--type", "pdf", "--modified", "yesterday"]) == 0
    assert capsys.readouterr().out.splitlines() == [path]
    assert scans == 1

    assert cli.main(["search", "Bill", "--min-bytes", "5"]) == 0
    assert "No matches" in capsys.readouterr().out


def test_search_watch(root, monkeypatch, capsys):
    path = root / "new.png"

    def fake_sleep(seconds):
        assert seconds == filetree.WATCH_INTERVAL_S
        if path.exists():
            raise KeyboardInterrupt
        path.touch()
        t = root.stat().st_mtime + 3
        os.utime(root, (t, t))

    monkeypatch.setattr(filetree.time, "sleep", fake_sleep)
    assert cli.main(["search", "--watch", "--type", "image"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("No matches")
    assert lines[1] == str(path)


def test_search_filter_validation(root, capsys):
    assert cli.main(["search", "--min-bytes", "-1"]) == 2
    assert "negative" in capsys.readouterr().err
    assert cli.main(["search"]) == 2
    assert "pattern or metadata filter" in capsys.readouterr().err

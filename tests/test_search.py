"""Offline CLI tests using a temporary index and temporary search roots."""

import os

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

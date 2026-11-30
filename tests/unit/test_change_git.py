from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

from releaseguard_agent.services.change_git import ChangeSnapshot


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "test")
    git(tmp_path, "config", "user.email", "test@example.test")
    (tmp_path / "app.py").write_text("def get_order(): return 1\n", encoding="utf-8")
    (tmp_path / "订单 客户.py").write_text("print(get_order())\n", encoding="utf-8")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    (tmp_path / "app.py").write_text("def get_order(): return {}\n", encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "config/.env.local").write_text("hidden_marker=hidden_token\n", encoding="utf-8")
    (tmp_path / "example.py").write_text('api_key = "sk-fake_sample_key"\n', encoding="utf-8")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "head")
    return tmp_path


def test_tracks_committed_diff_and_caller_even_with_dirty_worktree(repo: Path) -> None:
    compare = ChangeSnapshot(repo, "HEAD~1", "HEAD")
    assert compare.base == git(repo, "rev-parse", "HEAD~1")
    assert compare.head == git(repo, "rev-parse", "HEAD")
    (repo / "app.py").write_text("dirty worktree\n", encoding="utf-8")
    assert "return {}" in compare.diff()
    assert "dirty worktree" not in compare.diff()
    assert "订单 客户.py:1:print(get_order())" in compare.search("get_order")
    assert compare.read("app.py", 1, 1) == "app.py:1:def get_order(): return {}"
    assert compare.search("nonexistent") == ""
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "later")
    assert compare.head != git(repo, "rev-parse", "HEAD")
    assert "return {}" in compare.read("app.py")


def test_sensitive_files_and_embedded_credentials_are_omitted(repo: Path) -> None:
    compare = ChangeSnapshot(repo, "HEAD~1", "HEAD")
    assert "hidden_marker" not in compare.diff()
    assert "hidden_marker" not in compare.diff("config")
    assert ".env.local" not in compare.changed_paths()
    assert compare.search("hidden_marker") == ""
    for output in (compare.diff(), compare.search("api_key"), compare.read("example.py")):
        assert "sk-fake_sample_key" not in output
        assert "[REDACTED]" in output
    for path in ("../app.py", "config/.env.local", ".git/config", "foo:bar", "/app.py"):
        with pytest.raises(ValueError):
            compare.read(path)
    with pytest.raises(ValueError):
        compare.search("first\nsecond")


@pytest.mark.parametrize("ref", ["--help", "HEAD:app.py", "HEAD..HEAD", "refs/heads/missing"])
def test_invalid_refs_fail_without_exposing_user_input(repo: Path, ref: str) -> None:
    with pytest.raises(ValueError):
        ChangeSnapshot(repo, ref, "HEAD")


def test_valid_branch_can_contain_build_metadata(repo: Path) -> None:
    git(repo, "branch", "release/1.2.3+build")
    assert ChangeSnapshot(repo, "HEAD~1", "release/1.2.3+build").head == git(
        repo, "rev-parse", "HEAD"
    )


def test_output_limits_are_explicit_and_ignore_custom_diff_helpers(repo: Path) -> None:
    (repo / "app.py").write_text("print(3)\n" * 6000, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "many")
    git(repo, "config", "diff.external", "nonexistent-review-diff-helper")
    compare = ChangeSnapshot(repo, "HEAD~1", "HEAD")
    for output in (compare.diff(), compare.search("print")):
        assert len(output) < 25_000
        assert output.endswith("[输出已截断]")
    assert compare.read("app.py", 6000) == "app.py:6000:print(3)"
    assert compare.read("app.py", 8000) == ""

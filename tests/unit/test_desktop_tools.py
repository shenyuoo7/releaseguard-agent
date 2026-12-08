import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    from releaseguard_agent.desktop_tools import handle_request

    root = tmp_path / "待审仓库"
    root.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "user-state"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "user-state"))
    monkeypatch.setenv("RG_DESKTOP_STATE_DIR", str(tmp_path / "explicit-state"))
    monkeypatch.delenv("RELEASEGUARD_EMBEDDING_PROVIDER", raising=False)

    def call(action, **kwargs):
        return handle_request({"action": action, "cwd": str(root), **kwargs})

    return root, call


def test_scoped_check_reports_only_selected_rules_and_never_imports_tests(bridge):
    root, call = bridge
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_bad.py").write_text(
        f"from pathlib import Path\nPath({str(root / 'executed')!r}).touch()\n",
        encoding="utf-8",
    )
    result = call("check", check="pytest-config")
    assert result["ok"] and result["tests_executed"] is False
    assert {row["rule_id"] for row in result["findings"]} == {
        "RG-TEST-006",
        "RG-TEST-007",
    }
    assert "release_allowed" not in result
    assert not (root / "executed").exists()


def test_rules_report_real_fallback_and_citations(bridge):
    _, call = bridge
    result = call("rules", query="pytest configuration", mode="vector")
    assert result["requested_mode"] == "vector" and result["mode_used"] == "bm25"
    assert result["degraded_reason"] == "embedding_unavailable"
    assert any(
        row["rule_id"] == "RG-TEST-006"
        and row["source_url"].startswith("https://")
        and row["chunk_id"]
        and row["text"]
        for row in result["evidence"]
    )
    assert call("rules", query="xyzzy-unmatched", mode="bm25")["evidence"] == []


def test_full_and_verify_use_saved_workspace_findings_without_raw_source(bridge):
    root, call = bridge
    app = root / "app.py"
    app.write_text(
        "from flask import Flask\napp = Flask(__name__)\n"
        "app.run(debug=True) # PRIVATE_MARKER_DO_NOT_RETURN\n",
        encoding="utf-8",
    )
    before = call("full")
    assert before["ok"] and before["release_allowed"] is False
    debug = next(row for row in before["findings"] if row["rule_id"] == "RG-SEC-002")
    assert debug["blocking"] and debug["file"] == "app.py" and debug["line"] == 3
    assert before["route_history"]
    snapshot = (
        root.parent / "explicit-state" / "baselines" / (before["baseline"] + ".json")
    )
    assert snapshot.is_file() and "PRIVATE_MARKER" not in snapshot.read_text(
        encoding="utf-8"
    )
    assert "PRIVATE_MARKER" not in json.dumps(before)
    assert list(root.iterdir()) == [app]
    app.write_text("from flask import Flask\napp = Flask(__name__)\n", encoding="utf-8")
    after = call("verify", baseline=before["baseline"])
    assert any(
        key.startswith("RG-SEC-002::") for key in after["verification"]["resolved"]
    )
    assert not after["verification"]["new"] and after["verification"]["unchanged"]
    assert after["baseline"] != before["baseline"]
    sibling = root.parent / "another"
    sibling.mkdir()
    with pytest.raises(ValueError, match="baseline"):
        call("verify", baseline=before["baseline"], cwd=str(sibling))
    with pytest.raises(ValueError, match="baseline"):
        call("verify", baseline="../elsewhere")


def test_layout_cannot_count_a_test_outside_the_workspace(bridge):
    root, call = bridge
    outside = root.parent / "other"
    outside.mkdir()
    (outside / "test_external.py").touch()
    (root / "pytest.ini").write_text(
        "[pytest]\ntestpaths = ../other\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="workspace"):
        call("check", check="test-layout")


def test_stdio_accepts_utf8_and_rejects_invalid_input_without_traceback(bridge):
    root, _ = bridge
    command = [sys.executable, "-P", "-B", "-m", "releaseguard_agent.desktop_tools"]
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")}
    for payload, success in (
        ({"cwd": str(root), "action": "check", "check": "dependencies"}, True),
        ({"cwd": str(root), "action": "not-a-tool"}, False),
    ):
        result = subprocess.run(
            command,
            input=json.dumps(payload, ensure_ascii=False),
            encoding="utf-8",
            capture_output=True,
            env=env,
            cwd=root.parent,
        )
        assert (result.returncode == 0) is success
        assert json.loads(result.stdout)["ok"] is success
        assert "Traceback" not in result.stderr


def test_snapshot_test_reports_unavailable_without_an_engine(bridge, monkeypatch):
    from releaseguard_agent.services import change_test_runner

    root, call = bridge
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "test_example.py").write_text(
        "def test_example(): assert True\n", encoding="utf-8"
    )
    subprocess.run(["git", "-C", str(root), "add", "test_example.py"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "sample",
        ],
        check=True,
    )
    which = change_test_runner.shutil.which
    monkeypatch.setattr(
        change_test_runner.shutil,
        "which",
        lambda name: None if name == "docker" else which(name),
    )
    row = call("test", node="test_example.py::test_example", base="HEAD", head="HEAD")
    assert row["base"] == row["head"] == "unavailable"
    assert len(row["base_commit"]) == 40 and row["head_commit"] == row["base_commit"]

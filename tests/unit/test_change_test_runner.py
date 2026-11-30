from pathlib import Path
from unittest.mock import Mock

from releaseguard_agent.services.change_test_runner import run_snapshot_test


def test_runs_two_pinned_archives_with_no_network_and_no_host_mounts(monkeypatch):
    snapshot = Mock(base="a" * 40, head="b" * 40, root=Path("."))
    snapshot.archive.side_effect = [b"base", b"head"]
    snapshot.blob_id.return_value = "same-test-file"
    calls = []
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.setenv("DOCKER_HOST", "unix:///var/run/docker.sock")

    def docker(argv, **kwargs):
        calls.append(argv)
        assert kwargs["input"] in {b"base", b"head"}
        return Mock(returncode=0, stdout=b"passed\n" if len(calls) == 1 else b"failed\n")

    monkeypatch.setattr("releaseguard_agent.services.change_test_runner.subprocess.run", docker)
    monkeypatch.setattr("releaseguard_agent.services.change_test_runner.shutil.which", lambda _: "docker")
    outcome = run_snapshot_test(snapshot, "tests/test_api.py::test_old_request")
    assert (outcome["base"], outcome["head"]) == ("passed", "failed")
    for command in calls:
        assert "--network=none" in command
        assert "--read-only" in command and "--cap-drop=ALL" in command
        assert "--pull=never" in command
        assert "--mount" not in command and "-v" not in command


def test_only_same_single_file_test_is_eligible(monkeypatch):
    snapshot = Mock(base="a" * 40, head="b" * 40)
    snapshot.blob_id.side_effect = ["different-base", "different-head"]
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.setenv("DOCKER_HOST", "unix:///var/run/docker.sock")
    monkeypatch.setattr("releaseguard_agent.services.change_test_runner.shutil.which", lambda _: "docker")
    for node in ("--help", "../../secret.py::test_read", "tests/test_api.py::test_old_request"):
        outcome = run_snapshot_test(snapshot, node)
        assert (outcome["base"], outcome["head"]) == ("unavailable", "unavailable")
    snapshot.archive.assert_not_called()


def test_remote_docker_host_never_sees_repo_archive(monkeypatch):
    snapshot = Mock()
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.setenv("DOCKER_HOST", "ssh://remote.example")
    monkeypatch.setattr("releaseguard_agent.services.change_test_runner.shutil.which", lambda _: "docker")
    outcome = run_snapshot_test(snapshot, "test_api.py::test_old_request")
    assert (outcome["base"], outcome["head"]) == ("unavailable", "unavailable")
    snapshot.archive.assert_not_called()

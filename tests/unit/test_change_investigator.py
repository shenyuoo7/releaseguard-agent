import json
from pathlib import Path
from typing import Any, cast

from releaseguard_agent.llm import FakeLLMClient, LLMRuntime
from releaseguard_agent.services.change_git import ChangeSnapshot
from releaseguard_agent.services.change_investigator import MAX_TURNS, investigate


class Snapshot:
    root = Path(".")
    base = "a" * 40
    head = "b" * 40

    def diff(self, path: str | None = None) -> str:
        if path:
            return f"file-specific diff: {path}"
        return "- id: optional\n+ id: required\n+ api_key = 'secret-sample'"

    def changed_paths(self) -> str:
        return "orders.py"

    def search(self, query: str) -> str:
        assert query == "orders.create"
        return "client.py:12:orders.create()"

    def read(self, path: str, start: int = 1, count: int = 50) -> str:
        if path == "client.py" and start <= 12 < start + count:
            return "client.py:12:orders.create()"
        raise ValueError("missing location")


def client_for(*actions: dict[str, Any]) -> tuple[FakeLLMClient, LLMRuntime]:
    client = FakeLLMClient([json.dumps(a) for a in actions])
    return client, LLMRuntime(
        mode="configured", provider="fake", model="fake", client=client
    )


READ = {"action": "read", "path": "client.py"}
NODE = "tests/test_orders.py::test_create"
FINDING = {
    "title": "旧调用缺少字段",
    "path": "client.py",
    "line": 12,
    "reason": "旧调用未传 id",
    "test": NODE,
}


def test_adaptive_cross_file_review_has_read_evidence_and_authoritative_test():
    snapshot = cast(ChangeSnapshot, Snapshot())
    client, runtime = client_for(
        {"action": "search", "query": "orders.create"},
        READ,
        {"action": "test", "node": NODE},
        {"action": "finish", "findings": [FINDING]},
    )

    def run_test(snap: ChangeSnapshot, node: str) -> dict[str, Any]:
        assert snap is snapshot and node == NODE
        return {"base": "passed", "head": "failed", "detail": "regression"}

    result = investigate(snapshot, runtime, [], test_runner=run_test)
    (row,) = result["findings"]
    assert row["status"] == "reproduced"
    assert "client.py:12" in row["evidence"] and "orders.create()" in row["evidence"]
    assert "未传 id" in row["reason"]
    assert "secret-sample" not in client.calls[0].messages[-1].content
    assert "client.py:12" in client.calls[1].messages[-1].content
    assert not result["partial"]


def test_model_cannot_invent_line_or_execution_result():
    _, runtime = client_for(
        READ,
        {
            "action": "finish",
            "findings": [
                dict(FINDING, status="reproduced", evidence="passed pytest"),
                dict(FINDING, path="unseen.py"),
            ],
        },
    )
    result = investigate(cast(ChangeSnapshot, Snapshot()), runtime, [])
    (row,) = result["findings"]
    assert result["partial"] and row["status"] == "needs_verification"
    assert "passed pytest" not in row["evidence"] and not result["tests"]


def test_recheck_requires_recorded_failure_and_same_test_to_pass():
    snapshot = cast(ChangeSnapshot, Snapshot())
    prior = dict(
        FINDING,
        id="abc",
        status="reproduced",
        test_evidence={"base": "passed", "head": "failed"},
    )
    finish: dict[str, Any] = {"action": "finish", "findings": []}
    client, runtime = client_for(finish)

    def passing(snap: ChangeSnapshot, node: str) -> dict[str, Any]:
        assert snap is snapshot and node == NODE
        return {"base": "passed", "head": "passed", "detail": "ok"}

    (row,) = investigate(snapshot, runtime, [prior], test_runner=passing)["findings"]
    assert (row["id"], row["status"]) == ("abc", "test_passed")
    assert any("client.py:12" in m.content for m in client.calls[0].messages)
    _, runtime = client_for(finish)
    (row,) = investigate(snapshot, runtime, [prior])["findings"]
    assert row["status"] == "needs_recheck"
    _, runtime = client_for(finish)
    (row,) = investigate(
        snapshot, runtime, [dict(prior, test_evidence={})], test_runner=passing
    )["findings"]
    assert row["status"] == "needs_recheck"


def test_invalid_commands_are_bounded_and_never_run():
    _, runtime = client_for(
        *[{"action": "bash", "command": "echo anything"}] * MAX_TURNS
    )
    result = investigate(cast(ChangeSnapshot, Snapshot()), runtime, [])
    assert result["partial"] and not result["findings"] and len(result["commands"]) == 2


def test_recheck_preserves_initial_failure_after_an_unverified_run():
    snapshot = cast(ChangeSnapshot, Snapshot())
    prior = dict(FINDING, id="abc", status="reproduced",
                 test_evidence={"base": "passed", "head": "failed"})
    finish: dict[str, Any] = {"action": "finish", "findings": []}
    _, runtime = client_for(finish)
    unverified = investigate(snapshot, runtime, [prior])["findings"]
    assert unverified[0]["status"] == "needs_recheck"
    _, runtime = client_for(finish)
    fixed = investigate(snapshot, runtime, unverified, test_runner=lambda *_: {
        "base": "passed", "head": "passed",
    })
    assert fixed["findings"][0]["status"] == "test_passed"

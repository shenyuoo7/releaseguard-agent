"""One-shot UTF-8 JSON interface for the ReleaseGuard desktop workspace tools."""

from __future__ import annotations

import codecs
import hashlib
import json
import os
import re
import sys
from contextvars import ContextVar
from pathlib import Path
from typing import Any
from uuid import uuid4

from releaseguard_agent.checkers.python.test_structure_checker import (
    TestStructureChecker,
)
from releaseguard_agent.core.checker_runner import CheckerRunner
from releaseguard_agent.core.default_checkers import get_default_python_checkers
from releaseguard_agent.models.check_result import CheckResult, CheckStatus, RiskLevel


SCOPES = {
    "pytest-config": {"pytest_config_checker"},
    "test-layout": {"test_structure_checker"},
    "dependencies": {"dependency_checker"},
    "docker": {"docker_checker", "docker_style_checker"},
    "fastapi": {"fastapi_detector"},
    "flask": {"flask_detector"},
}


class RequestError(ValueError):
    """An error whose message is suitable for the desktop client."""


def _string(request: dict[str, Any], name: str, limit: int = 4096) -> str:
    value = request.get(name)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise RequestError(f"A valid {name} is required.")
    return value.strip()


_active_scan: ContextVar[tuple[Path, list[bool]] | None] = ContextVar(
    "desktop_static_scan", default=None
)
_hook_installed = False


def _bound_scan_reads(event: str, args: tuple[Any, ...]) -> None:
    if event not in {"open", "os.scandir", "os.listdir", "pathlib.Path.rglob"}:
        return
    scope = _active_scan.get()
    if scope is None:
        return
    root, violations = scope
    path = args[0]
    if isinstance(path, (str, bytes, os.PathLike)):
        if not Path(os.fsdecode(path)).resolve().is_relative_to(root):
            violations.append(True)
            raise PermissionError(
                "Static scan attempted to read outside the workspace."
            )


class _StaticRunner(CheckerRunner):
    def run(self, project_path: Path) -> list[CheckResult]:
        # Path.rglob can be directed outside the repository by pytest testpaths.
        # Some checkers catch read errors, so check the recorded violation after run().
        global _hook_installed
        if not _hook_installed:
            codecs.lookup("utf-8-sig")
            sys.addaudithook(_bound_scan_reads)
            _hook_installed = True
        violations: list[bool] = []
        token = _active_scan.set((project_path, violations))
        try:
            for checker in self.checkers:
                if isinstance(checker, TestStructureChecker):
                    entries = checker._extract_configured_testpaths(project_path)
                    if any(
                        not (project_path / entry)
                        .resolve()
                        .is_relative_to(project_path)
                        for entry in entries
                    ):
                        raise RequestError("Configured testpaths leave the workspace.")
            rows = super().run(project_path)
        finally:
            _active_scan.reset(token)
        if violations:
            raise RequestError("Static scan encountered a path outside the workspace.")
        return rows


def _finding(result: CheckResult, root: Path) -> dict[str, Any]:
    path = Path(result.file_path).resolve() if result.file_path else root
    relative = path.relative_to(root).as_posix() if path.is_relative_to(root) else None
    line = None
    if relative and relative != ".":
        location = re.compile(
            r"^(?:[^:\n]+: |[^:\n]+ at )?"
            + re.escape(relative)
            + r":([1-9]\d*)(?:-\d+)?: "
        )
        for evidence in result.evidence:
            match = location.match(evidence.replace("\\", "/"))
            if match:
                line = int(match[1])
                break
    return {
        "checker": result.checker_name,
        "rule_id": result.rule_id,
        "status": result.status.value,
        "risk_level": result.risk_level.value,
        "blocking": result.should_block_release,
        "title": result.title,
        "file": relative,
        "line": line,
        "recommendation": result.recommendation,
    }


def _rules(request: dict[str, Any]) -> dict[str, Any]:
    from releaseguard_agent.rag import (
        RuleRetrievalService,
        build_embedding_model,
        get_default_rule_index_path,
    )

    query = _string(request, "query", 1000)
    mode = request.get("mode", "hybrid")
    if mode not in ("exact", "bm25", "hybrid", "vector"):
        raise RequestError("Unsupported rule retrieval mode.")
    index = get_default_rule_index_path()
    # Remote embeddings receive only the explicit rule query and the bundled
    # public corpus. Repository findings never enter this retrieval client.
    provider_error = None
    if mode in ("hybrid", "vector"):
        try:
            model = build_embedding_model(os.environ)
            result = RuleRetrievalService(index, embed_model=model).retrieve(
                query, mode=mode
            )
        except Exception:
            result = RuleRetrievalService(index).retrieve(query, mode="bm25")
            provider_error = "embedding_provider_error"
    else:
        result = RuleRetrievalService(index).retrieve(query, mode=mode)
    return {
        "requested_mode": mode,
        "mode_used": result.mode_used,
        "degraded_reason": provider_error or result.degraded_reason,
        "evidence": [
            {
                "rule_id": item.rule_id,
                "chunk_id": item.chunk_id,
                "evidence_id": item.evidence_id,
                "source_url": item.source_url,
                "local_source": item.local_source,
                "text": item.text,
                "retrieval_method": item.retrieval_method,
                "score": item.raw_score,
                "blocking_policy": item.metadata.get("blocking_policy"),
            }
            for item in result.evidence
            if result.mode_used != "bm25" or item.raw_score > 0
        ],
    }


def _baseline_dir(root: Path) -> Path:
    configured = os.environ.get("RG_DESKTOP_STATE_DIR")
    runtime = Path(__file__).resolve().parents[2] / ".runtime" / "desktop"
    preferred = Path(configured) if configured else runtime
    if not preferred.is_absolute():
        raise RequestError("RG_DESKTOP_STATE_DIR must be an absolute directory.")
    directory = (preferred / "baselines").resolve()
    if not directory.is_relative_to(root):
        return directory
    # A self-review still needs a baseline outside the reviewed repository.
    if os.name == "nt":
        home = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    else:
        home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    directory = (home / "ReleaseGuard" / "desktop" / "baselines").resolve()
    if directory.is_relative_to(root):
        raise RequestError("The baseline store must be outside the reviewed workspace.")
    return directory


def _workspace_id(root: Path) -> str:
    return hashlib.sha256(os.fsencode(os.path.normcase(str(root)))).hexdigest()


def _save_baseline(
    directory: Path, root: Path, results: tuple[CheckResult, ...]
) -> str:
    # The verifier needs only finding identities, statuses and risk levels.
    data = {
        "workspace": _workspace_id(root),
        "issues": [
            [r.checker_name, r.rule_id, r.title, r.status.value, r.risk_level.value]
            for r in results
            if r.status in (CheckStatus.FAILED, CheckStatus.WARNING)
        ],
    }
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    baseline = uuid4().hex
    path = directory / (baseline + ".json")
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),
        "w",
        encoding="utf-8",
    ) as stream:
        json.dump(data, stream, ensure_ascii=False)
    return baseline


def _load_baseline(directory: Path, root: Path, baseline: object):
    from releaseguard_agent.services import (
        ReleaseReviewArtifacts,
        ReleaseReviewResult,
        build_result_summary,
    )

    if not isinstance(baseline, str) or not re.fullmatch(r"[0-9a-f]{32}", baseline):
        raise RequestError("A prior full review baseline ID is required.")
    path = directory / (baseline + ".json")
    if path.is_symlink() or not path.is_file():
        raise RequestError("Unknown review baseline.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["workspace"] != _workspace_id(root):
            raise RequestError("The baseline belongs to a different workspace.")
        results = tuple(
            CheckResult(
                name, CheckStatus(status), RiskLevel(risk), title, "", rule_id=rule_id
            )
            for name, rule_id, title, status, risk in data["issues"]
        )
    except RequestError:
        raise
    except (KeyError, TypeError, ValueError):
        raise RequestError("Invalid saved baseline.") from None
    return ReleaseReviewResult(
        project_path=root,
        include_pytest_execution=False,
        check_results=results,
        summary=build_result_summary(results),
        report_payload={},
        advice_result=None,
        retrieval_evidence=(),
        artifacts=ReleaseReviewArtifacts(),
    )


def _review(request: dict[str, Any], root: Path, action: str) -> dict[str, Any]:
    from langsmith import tracing_context
    from releaseguard_agent.services import ReleaseReviewService, build_result_summary
    from releaseguard_agent.services.agent_workflow_service import (
        ReleaseAgentWorkflowService,
    )

    checkers = get_default_python_checkers(include_pytest_execution=False)
    if action == "check":
        scope = _string(request, "check", 64)
        if scope not in SCOPES:
            raise RequestError("Unsupported check. Choose " + ", ".join(SCOPES) + ".")
        runner = _StaticRunner(c for c in checkers if c.name in SCOPES[scope])
        rows = runner.run(root)
        return {
            "check": scope,
            "tests_executed": False,
            "summary": build_result_summary(rows),
            "findings": [_finding(row, root) for row in rows],
        }

    directory = _baseline_dir(root)
    prior = (
        _load_baseline(directory, root, request.get("baseline"))
        if action == "verify"
        else None
    )
    service = ReleaseReviewService(
        runner_factory=lambda **kwargs: _StaticRunner(checkers)
    )
    with tracing_context(enabled=False):
        workflow = ReleaseAgentWorkflowService(review_service=service).run(
            project_path=root,
            include_pytest_execution=False,
            retrieval_mode="bm25",
            baseline_review=prior,
        )
    outcome = workflow.review
    evidence = workflow.state.get("evidence", ())
    response = {
        "tests_executed": False,
        "release_allowed": outcome.release_allowed,
        "summary": outcome.summary,
        "findings": [
            _finding(row, root)
            for row in outcome.check_results
            if row.status in (CheckStatus.FAILED, CheckStatus.WARNING)
        ],
        "baseline": _save_baseline(directory, root, outcome.check_results),
        "route_history": workflow.state.get("route_history", []),
        "manual_review_required": workflow.state.get("manual_review_required", False),
        "evidence": [
            {"rule_id": e.rule_id, "chunk_id": e.chunk_id, "source_url": e.source_url}
            for e in evidence
        ],
    }
    if workflow.verification is not None:
        response["verification"] = workflow.verification.to_dict()
    return response


def handle_request(request: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(request, dict):
        raise RequestError("Expected a JSON object.")
    action = _string(request, "action", 20)
    root = Path(_string(request, "cwd", 32767))
    if not root.is_absolute() or not root.is_dir():
        raise RequestError("An existing absolute workspace directory is required.")
    root = root.resolve()
    if action == "rules":
        result = _rules(request)
    elif action in ("check", "full", "verify"):
        result = _review(request, root, action)
    elif action == "test":
        from releaseguard_agent.services.change_git import ChangeSnapshot
        from releaseguard_agent.services.change_test_runner import run_snapshot_test

        node = _string(request, "node", 400)
        try:
            snap = ChangeSnapshot(
                root, _string(request, "base", 200), _string(request, "head", 200)
            )
        except ValueError:
            raise RequestError(
                "Choose a Git workspace root and two valid local commit refs."
            ) from None
        result = {
            "node": node,
            "base_commit": snap.base,
            "head_commit": snap.head,
            **run_snapshot_test(snap, node),
        }
    else:
        raise RequestError("Unsupported action.")
    return {"ok": True, "action": action, **result}


def main() -> int:
    try:
        data = sys.stdin.buffer.read(65537)
        if len(data) > 65536:
            raise RequestError("Request exceeds 64 KiB.")
        result = handle_request(json.loads(data.decode("utf-8-sig")))
    except RequestError as exc:
        result = {"ok": False, "error": str(exc)}
    except (UnicodeError, json.JSONDecodeError):
        result = {"ok": False, "error": "Expected one UTF-8 JSON request."}
    except Exception as exc:
        result = {
            "ok": False,
            "error": f"ReleaseGuard could not complete the request ({type(exc).__name__}).",
        }
    sys.stdout.buffer.write(
        (json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8")
    )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

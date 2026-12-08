# ReleaseGuard Agent

ReleaseGuard Agent is a deterministic-first, role-based multi-agent RAG system
for pre-release software review.

It scans a project before release, runs deterministic release-readiness checks,
enriches findings with rule evidence, and writes human-readable and
machine-readable artifacts for review.

## 最简单使用方式

### ReleaseGuard 桌面会话

Windows 下双击 `ReleaseGuard-Harness.cmd` 打开独立窗口。使用已安装的
[DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) 0.2.1-rc.2
运行会话、工作区和工具轨迹。Harness 上游使用 MIT 许可证。需要 Python 3.11+
和项目的 Python 依赖、Git for Windows，以及 Edge 或 Chrome。默认模型使用
当前环境中的 `DEEPSEEK_API_KEY`，也可在独立窗口配置模型。需要时通过
`RELEASEGUARD_DSH_DIR` 指定 Harness 安装目录，通过 `RG_PYTHON` 指定已安装
`requirements.txt` 的虚拟环境解释器。

首页默认打开内置的 `fastapi_bad_project`。可以先问「只看 src/main.py，/health
返回什么」，再追问「依赖清单里有没有声明这个框架」。点开「审查证据」，在
对话旁查看 Git Bash 命令、输出及规则检查结果。「轨迹」可查看完整过程。
通过工作区按钮可添加自己的仓库。选择线上模型后，工具返回给
模型的相关代码和命令输出会随模型请求发送。窗口会话与审查基线保存在
`.runtime/harness/`。

日常对话由模型按问题选取读文件、搜索或 Git 对比操作。明确要求执行整库发布
审查或基线复验时，会出现一次确认，结论由已有发布规则生成。若需执行现有的
回归用例，可指定提交对和 pytest 节点，请求在预构建的本地 Docker 测试镜像中
运行。CLI 和 FastAPI 仍可用于 CI 和脚本调用。

### 发布报告

Windows 用户双击项目根目录的 `ReleaseGuard.bat`。程序会启动仅监听
`127.0.0.1` 的本地服务并自动打开浏览器首页。基础扫描无需 API Key；选择
“AI 智能审查”前，必须在页面中配置 Provider、Model 和 API Key，并成功完成
一次用户主动触发的真实连接测试。核心结果直接显示在浏览器中。

首页可进入“查看全部历史记录”。`/history` 按时间倒序分页展示本机
`outputs/runs/` 中的审查结果，并支持搜索、筛选、下载、从清单隐藏、恢复和
经过二次确认的单条彻底删除。历史报告不会被当作缓存自动清理；存储建议页
只做只读统计，不提供“一键清理全部”。

旧中文命令行菜单仍可通过 `ReleaseGuard.bat -Action Menu` 使用，但它是兼容入口，
不是普通用户的默认体验。Swagger 保留在 `/docs` 供开发者使用。

### 代码变更审查

在首页选择一个本地 Git 仓库，再选择「代码变更审查」。基线和目标默认分别为
`HEAD~1` 与 `HEAD`，也可以填分支名或提交 SHA。运行开始时会固定两个提交。
配置并测试模型连接后，Agent 读取提交的 diff，根据线索使用 Git 搜索调用方和读取
源文件。结果页展示可定位的意见、调查命令和证据。提交修复后，可从结果页使用
同一仓库和基线复验，新记录会链接到原审查。审查使用已提交的文件。
配置的模型会收到本次调查所需的代码片段。

运行测试是可选项。在项目根目录构建本地镜像后，从页面勾选「使用本地 Docker
镜像运行相关 pytest 测试」。

```powershell
docker build -t releaseguard-review-tests:local -f Dockerfile.review-tests .
```

目标项目需要额外依赖时，可在此镜像中预装。审查执行时会把基线与目标快照分别送入
无网络、无宿主文件挂载的容器，运行两边都存在且测试文件相同的单个 pytest 节点。
测试使用 Git 归档，归档内容受项目的 `export-ignore` 和 `export-subst` 设置影响。
只有基线通过、目标失败才标为「测试确认回归」。复验会记录原失败测试是否通过。
Docker 或测试依赖不可用时，结果页会显示对应状态。

Phase 1 focuses on Python projects, including:

- `python-generic`
- `fastapi`
- `flask`

The local browser UI is the primary product entry point. The CLI, compatibility
menu, and synchronous API remain available for advanced use. Basic scans call
the deterministic service; AI reviews call the role-based Agent workflow only
after a real provider connection test succeeds.

## What it checks today

ReleaseGuard Agent currently includes checks for:

- Python dependency declarations
- `.env.example` presence
- Test directory structure
- Pytest configuration
- Optional pytest execution
- FastAPI project signals
- Flask project signals
- Dockerfile readiness
- Dockerfile style
- Rule evidence enrichment
- Deterministic release decision advice
- Trace artifact output for observability

## Generated artifacts

A full CLI run can generate the following files:

| Artifact | Purpose |
| --- | --- |
| `release_report.md` | Human-readable release readiness report. |
| `check_result.json` | Machine-readable raw check results and summary. |
| `release_checklist.md` | Operator checklist grouped by blockers, warnings, passed checks, and skipped checks. |
| `release_decision_advice.md` | Human-readable deterministic release decision advice. |
| `release_decision_advice.json` | Machine-readable release decision advice payload. |
| `trace.json` | Observability trace for the CLI run, including inputs, outputs, environment summary, and decision summary. |

## Quick start

命令行用户也可以从项目根目录直接传入 CLI 参数：

```powershell
.\ReleaseGuard.bat -Action Check -ProjectPath sample_projects\clean_python_project -NoPause
```

`ReleaseGuard.bat` without arguments opens the local browser product. Its
PowerShell launcher sets the project environment, starts Uvicorn on loopback,
waits for `/health`, and opens `/`. It does not duplicate review business logic.

The equivalent direct Python command is:

```powershell
$env:PYTHONPATH = "src"
.venv\Scripts\python.exe -m releaseguard_agent.cli.main check sample_projects\clean_python_project --format json --output-dir outputs\demo-report --checklist-output-dir outputs\demo-checklist --agent-advice-output-dir outputs\demo-advice --trace-output-dir outputs\demo-trace
```

This command runs ReleaseGuard against the clean Python sample project and
writes all supported artifacts.

Expected output directories:

```text
outputs/
├── demo-report/
│   ├── release_report.md
│   └── check_result.json
├── demo-checklist/
│   └── release_checklist.md
├── demo-advice/
│   ├── release_decision_advice.md
│   └── release_decision_advice.json
└── demo-trace/
    └── trace.json
```

## Common CLI commands

The project does not yet have installable package metadata. Set
`$env:PYTHONPATH = "src"` once in the current PowerShell session before using
the CLI commands below.

Run checks with text output:

```powershell
.venv\Scripts\python.exe -m releaseguard_agent.cli.main check sample_projects\clean_python_project
```

Run checks with JSON output:

```powershell
.venv\Scripts\python.exe -m releaseguard_agent.cli.main check sample_projects\clean_python_project --format json
```

Skip dynamic pytest execution:

```powershell
.venv\Scripts\python.exe -m releaseguard_agent.cli.main check sample_projects\clean_python_project --skip-pytest-execution
```

Write standard report artifacts:

```powershell
.venv\Scripts\python.exe -m releaseguard_agent.cli.main check sample_projects\clean_python_project --format json --output-dir outputs\demo-report
```

Write release checklist artifacts:

```powershell
.venv\Scripts\python.exe -m releaseguard_agent.cli.main check sample_projects\clean_python_project --format json --checklist-output-dir outputs\demo-checklist
```

Write Agent advice artifacts:

```powershell
.venv\Scripts\python.exe -m releaseguard_agent.cli.main check sample_projects\clean_python_project --format json --agent-advice-output-dir outputs\demo-advice
```

Write trace artifacts:

```powershell
.venv\Scripts\python.exe -m releaseguard_agent.cli.main check sample_projects\clean_python_project --format json --trace-output-dir outputs\demo-trace
```

List default checkers:

```powershell
.venv\Scripts\python.exe -m releaseguard_agent.cli.main list-checkers
```

Search trusted release rules offline with BM25:

```powershell
.venv\Scripts\python.exe -m releaseguard_agent.cli.main search-rules "Docker health check" --mode bm25 --top-k 5
```

`--mode vector` and `--mode hybrid` use the configured embedding provider. If
none is configured, the command returns `mode_used: bm25` with an explicit
`embedding_unavailable` degradation reason instead of contacting a provider.

Run the conditional LangGraph workflow in deterministic mode:

```powershell
.venv\Scripts\python.exe -m releaseguard_agent.cli.main agent-review sample_projects\fastapi_bad_project --skip-pytest-execution
```

This command uses real graph nodes and conditional edges. `--enable-llm` is
explicit opt-in; without it, risk explanation and fix planning stay offline.
Add `--execution-trace-output-dir outputs\agent-trace` to persist the redacted
node/tool/retrieval/LLM event stream.

Compare a baseline snapshot with a user-modified snapshot:

```powershell
.venv\Scripts\python.exe -m releaseguard_agent.cli.main verify path\to\before path\to\after --skip-pytest-execution
```

ReleaseGuard never applies the change. It rescans both snapshots and reports
resolved, new, and unchanged findings.

Run the reproducible offline eval:

```powershell
.venv\Scripts\python.exe -m releaseguard_agent.cli.main evaluate
```

Run the fixed relation-RAG and project-memory eval:

```powershell
.venv\Scripts\python.exe -m releaseguard_agent.cli.main evaluate --dataset evals\datasets\relation_rag_memory_cases.json
```

This second dataset measures lightweight relation expansion derived only from
the trusted local rule corpus and transparent, local, content-addressed project
memory. It covers bounded local/graph-hybrid retrieval, verified path and
citation provenance, incremental changes and tombstones, older-version replay,
project isolation, explicit graph/memory fallback reasons, lifecycle exclusion,
and memory context budgets. Graph and memory enrichment are optional and fall
back or fail closed without fabricating graph paths or memory content.

This implementation intentionally does not provide heavy GraphRAG community
summaries, global Map-Reduce queries, LLM fact extraction, or external memory
sync. The fixed offline fixtures and any fake embeddings validate deterministic
mechanics and provenance only; they do not establish production semantic-search
quality.

## Docker demo

Build and run the local demonstration API image:

```powershell
docker build --tag releaseguard-agent:local .
docker run --detach --name releaseguard-demo --publish 8000:8000 releaseguard-agent:local
.venv\Scripts\python.exe scripts\http_health_smoke.py
docker rm --force releaseguard-demo
```

The image runs as a non-root user, defaults to deterministic mode, contains
the local rule corpus and sample projects, and is intended for demonstration
and CI smoke tests. It is not a sandbox for executing untrusted repositories.

## Exit codes

| Exit code | Meaning |
| ---: | --- |
| `0` | No blocking release issues were found. |
| `1` | One or more blocking release issues were found. |
| `2` | Usage error, such as an invalid project path or invalid output path. |

## Development checks

Run the full test suite:

```powershell
.venv\Scripts\python.exe -m pytest
```

Run quality and type checks:

```powershell
.venv\Scripts\python.exe -m ruff check src tests scripts
.venv\Scripts\python.exe -m mypy src\releaseguard_agent
```

Run CLI-focused tests:

```powershell
.venv\Scripts\python.exe -m pytest tests\unit\test_cli_main.py
```

Run sample-project integration tests:

```powershell
.venv\Scripts\python.exe -m pytest tests\integration\test_cli_sample_projects.py
```

Check whitespace issues before committing:

```powershell
git diff --check
```

## Documentation

More detailed documentation is available in:

- [Current implementation status](docs/IMPLEMENTATION_STATUS.md)
- [CLI usage](docs/usage/cli.md)
- [Synchronous API usage](docs/usage/api.md)
- [Docker demo](docs/usage/docker.md)
- [Current architecture](docs/architecture/current-architecture.md)

## Current project status

The project currently has a working CLI path for Python/FastAPI/Flask
release-readiness review, deterministic rule evidence enrichment, release
decision advice, report artifacts, checklist artifacts, and trace artifacts.
The CLI and `POST /reviews` delegate scanning to the shared
`ReleaseReviewService`. `GET /health` and synchronous `POST /verifications` are
also operational. Verification rescans caller-supplied before/after snapshots;
it never edits the reviewed repository.

Rule lookup now supports exact rule ID, BM25 Top-K, LlamaIndex in-memory vector
retrieval, and hybrid fusion with deduplication and deterministic reranking.
Vector and hybrid modes require an explicitly configured embedding provider;
without one they report the degradation and fall back to offline BM25. This is
retrieval infrastructure, not a claim that semantic quality has been validated
against a real embedding model. Verified immutable rule snapshots also support
bounded lightweight local relation expansion and graph/text fusion. Transparent
project memory is local, human-readable, versioned, project-scoped, lifecycle-
aware, and context-budgeted; it never replaces deterministic rule evidence.
Agent-callable tools and a compiled LangGraph
conditional workflow are implemented. Evidence, Risk, Fix Planner, and Verifier
are separate role nodes with typed state transfer; LLM output must cite supplied
Evidence IDs and cannot override deterministic blocking facts. Execution-level
trace and a fixed offline eval suite are implemented. The non-root local Docker
demo has passed image, API, user-ID, and Docker health checks. The Ubuntu
GitHub Actions workflow covers tests, Eval, lint, types, and container smoke;
its first remote Ubuntu run passed on commit `469dc48`. The eval's fake
embeddings validate repeatability and integration mechanics, not real
semantic-search quality. See the implementation status page for the
evidence-backed boundary.

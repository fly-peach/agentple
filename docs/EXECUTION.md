# 执行链路：一次任务从提交物到分数

这份文档只回答两个问题：**任务是怎么被跑起来的**，以及**哪个文件负责哪一段**。
所有路径以 WSL 为准（`~` = `/home/wt197`）。工作区已合并到 `~/ple/`：
`kit/`（官方 clone）、`agentple/`（提交物）、`experiments/`（run trace）、`env/`（脚本与日志）。

```
~/ple/
├── kit/           官方 google-research/ple clone（eval/run.py、kit/、sample_submissions/、local.env）
├── agentple/      提交物：harness 代码，独立 git 仓库
├── experiments/   每次 run 的 trace（--out 落点），不进提交仓库
└── env/           启动脚本、judge.env、serve.out/err、kitcheck.log
```

```
                        ┌─────────────────────── 宿主机 / WSL ───────────────────────┐
  eval/run.py  ──1──▶  kit build（按 submission.yaml 的 install/serve 构建 serve 镜像）
      │                      └─▶ ~/.cache/plebench/agentple/bundle.tar.gz → 镜像 /opt/harness
      │
      ├──2──▶ Harbor：每个任务起两个容器
      │            ┌────────────────────┐        ┌──────────────────────────────┐
      │            │ 任务容器（task world）│        │ serve 容器（我们的 harness）    │
      │            │ /app/files 或        │        │ /opt/harness/venv + {src}     │
      │            │ /filesystem …        │        │ python {src}/serve.py         │
      │            └─────────▲──────────┘        └──────────────▲───────────────┘
      │                      │ exec / read_file / write_file / http 帧              │
      │            ┌─────────┴──────────────────────────────────┴───────────────┐
      │            │ kit/relay.py：协议对端（WS client），把 task 帧发给 harness，   │
      │            │ 收 harness 的请求并在任务容器里执行，收 done 帧                │
      │            └────────────────────────────────────────────────────────────┘
      │
      ├──3──▶ Harbor 把 task.toml 里 artifacts=[...] 的路径拷出 → runs/<run>/…/artifacts/
      ├──4──▶ 验证容器（独立镜像，no-network）跑 tests/test.sh → grader/*（rubric 时问 judge）
      └──5──▶ 写 results.json / export.json；可选 export 到 entry 的 artifacts/
```

## 1. 我们自己的一侧：harness 怎么跑一个任务

`serve.py` → `agentcore/lifecycle.py:run_agent` 是唯一入口。

| 阶段 | 代码 | 做什么 |
|---|---|---|
| 建连接 | `taskbridge.py`（官方 vendor） | `taskbridge.run(solve)` 在 `0.0.0.0:$PORT` 监听；每来一个 task 帧建一个 `Session`（`workdir`/`instruction`/`limits`/`mcp_servers`/`deadline`） |
| 建运行时 | `lifecycle.py` | `ToolRuntime`（session、cfg、plan、checklist、stages、compaction 计数）；从 instruction 派生：交付物路径（`context/stages.extract_deliverables`）、要求清单（`context/requirements.extract`）、是否要缺件审计（`context/audit.needs_audit`） |
| 建 agent | `lifecycle.build_agent` | `Agent(model, system_prompt, deps_type=ToolRuntime, tools=registry.build_tools, capabilities=build_capabilities(), retries=2, max_concurrency=8)` |
| 跑 | `agent.run(instruction, deps=runtime, timeout=left-WRAP_UP_SEC, usage_limits=request_limit=None)` | 每一步由 capability 钩子介入，见下 |
| 收尾 | `lifecycle.run_agent` | 返回 `final_message`（超时/取消/异常都返回 `session.final_message`，绝不让任务无输出） |

### 每一步里发生了什么（capability 钩子）

`agentcore/context/compaction.py::ContextManager` 是唯一的 capability，四个钩子：

| 钩子 | 行为 | 相关模块 |
|---|---|---|
| `before_model_request` | ① 需要时压缩历史（一级裁剪 → 二级总结）；② 阶段边界用 `exec` 探针查交付物是否落盘（present/missing/stale）；③ verify/final 时**自己跑一遍交付物**做自检；④ 把注记塞进本次请求：`[budget]` / `[phase …]` / 要求清单 / `[audit]` / `Self-check:` | `context/history.py`、`stages.py`、`check.py`、`budget.py`、`audit.py` |
| `after_model_request` | 每个响应上报 `usage` 帧，并写一条 `model` 步日志 | `usage.py`、`obs.py` |
| `before_tool_execute` / `after_tool_execute` | 记工具名、入参摘要、结果大小/附件、耗时，写 `tool` 步日志 | `obs.py` |
| （工具内部） | 所有容器动作都走 `session.exec / read_file / write_file / http`，从不直连容器 | `tools/handlers/*` |

### 工具面（`tools/registry.py` 是唯一清单）

`bash`、`read_file`、`view_image`、`write_file`、`edit_file`、`apply_patch`、`update_plan`、`save_checklist`、`set_summary`、`verify_deliverable`、`get_context_remaining`、`new_context_window`；任务有 MCP server 时再加 `mcp_list_servers` / `mcp_list_tools` / `mcp_search` / `mcp_call`。

每个 handler 一个模块（`tools/handlers/<name>.py`），只做"把意图翻成协议帧 + 把结果缩成模型能读的文本"。

### 系统提示

`prompts/templates/*.md` → `prompts/instructions.py` 渲染：`system.md`（角色/环境/工作流/阶段/工具）、`engineering.md`（工程纪律 + 缺件报告规则）、`budget.md`、`compaction.md`、`summary_prefix.md`。

## 2. kit 一侧：谁起容器、谁执行帧、谁打分

| 环节 | 代码/文件 | 要点 |
|---|---|---|
| 构建 | `~/ple/kit/kit/build.py` | 按 `submission.yaml` 的 `install`/`serve` 在 debian:bookworm 里构建；只有 `/opt/harness` 被保留（bundle ≤2 GiB 压缩 / 8 GiB 解压）；本机必须 `DOCKER_CONFIG=~/.docker-noproxy`，否则构建容器会拿到不可达代理 |
| 注入模型 | `kit/models.py:363` | serve 容器拿 `MODEL_API/MODEL_NAME/MODEL_BASE_URL/MODEL_API_KEY`（`OPENAI_*` 同值），key 只对该模型有效 |
| 协议 | `kit/protocol.py` | `PORT=8765`、`MAX_FRAME_BYTES=16 MiB`、`MAX_IN_FLIGHT=8`（≤8 并发 action）、serve 必须 120 s 内 bind、cancel 后 10 s 内发 done |
| 执行帧 | `kit/relay.py` | `_session` 发 task 帧、`_exec/_read/_write/_http` 在任务容器里执行请求、`_cancel` 处理取消；`{"type":"usage"}` 与 `{"type":"log"}` 由 relay 记录 |
| 交付物 | 任务 `task.toml` 的 `artifacts = [...]` | Harbor 拷出 `/app/files`、`/logs/agent` 之类；落到 `runs/<run>/attempt1/jobs/dev/<task>__<id>/artifacts/` |
| 验证 | 任务 `tests/test.sh` + `tests/grader/*` | 在**独立验证容器**里跑（`verifier.environment_mode="separate"`、`network_mode="no-network"`、默认 1800 s），产出 `verifier/reward.json`；rubric/checks-judge 由 `grader/grade.py` 调 judge（`JUDGE_BASE_URL/JUDGE_API_KEY/JUDGE_MODEL`），产出逐条 `grade.json` |
| 汇总 | `eval/run.py` | `results.json`（score/status/seconds/tokens）+ `export.json`（每任务一行 + harness 信息 + dev_set 摘要） |

任务上限：每个任务 6 小时（`limits.agent_timeout_sec=21600`），本机为了迭代用 `MAX_TASK_SEC=900` 自己压短。

## 3. 目录职责（谁写谁）

| 路径 | 职责 | 谁写 |
|---|---|---|
| `~/ple/agentple` | **提交物**：harness 代码 + tests，独立 git 仓库 | 我们 |
| `~/ple/kit` | 官方 `google-research/ple`：`eval/run.py`、`kit/`、`sample_submissions/`、`docs/`、`local.env`（模型 key）、`runs/`（默认 run 落点） | 官方；我们只动 `local.env` 和 `runs/` |
| `~/ple/experiments` | 实验目录：`--out` 指定的固定名 run（A/B 对照用）+ `latest-step-log.log` | 我们（经 `--out`） |
| `~/.cache/plebench` | kit 缓存与 kit 侧日志：`agentple/{bundle.tar.gz, build.log, check.json, serve.log, relay*.log}`、`tasks`（→ Windows 侧 29 任务）、`task-images/` | kit |
| `/mnt/e/kaggle/physical-engineerings-last-exam` | Windows 侧数据集仓库：`data/tasks/<set>/tasks/<task>/`（instruction/task.toml/environment/tests）、`codex-main/`（参考，只读）、`AGENTS.md` | 只读 |
| `~/ple/env` | 启动脚本 + judge 配置（key 不入库）+ `serve.out/err`、`kitcheck.log` | 我们 |
| Docker 镜像 `plebench-serve:*`、`hb__*` | serve 镜像 / 每个任务的世界镜像 | kit 构建 |

## 4. 看一次 run 的 trace：四个文件

以 `~/ple/experiments/ds-on-2` 为例（分数 0.649）：

| 文件 | 内容 |
|---|---|
| `results.json` | 总分、status、耗时、tokens |
| `attempt1/jobs/dev/<task>__<id>/agent/trajectory.json` | ATIF 逐步轨迹：`message` / `tool_calls` / `observation` |
| `attempt1/jobs/dev/<task>__<id>/verifier/grade.json` | **rubric 逐条判定**：`index/score/passed/evidence/reason/weight/credited_fraction` |
| `attempt1/jobs/dev/<task>__<id>/agent/<name>.txt` | 协议帧原文（exec/read_file/write_file/http/done） |
| `artifacts/<task>/final_message.md`、`artifacts/<task>/files/...` | agent 的最终答复与交付物 |

harness 自己的事件流在 `~/ple/env/serve.err`（本地跑）或 `~/.cache/plebench/agentple/serve.log`（kit check 跑），一行一个 JSON：

```json
{"event":"phase","phase":"write","seconds_left":448,"missing":2,"stale":1,"requirements":8,"requirements_source":"instruction","audit":true,"steps":7}
{"event":"tool","tool":"bash","bytes":211,"seconds":0.28,"step":1}
{"event":"model","step":3,"input_tokens":7431,"output_tokens":1338,"context_pct":4.0}
{"event":"selfcheck","checked":3,"broken":["…/solution.py"],"verdicts":["solution.py: FAILED when run: Traceback …"]}
```

## 5. 三条常用命令

```bash
# 离线测试（无需网络/无 Docker）
cd ~/ple/agentple && .venv/bin/python -m unittest discover -s tests -t .

# 容器内全流程自检（build/model/listen/smoke/mcp/cancel）
env DOCKER_CONFIG=/home/wt197/.docker-noproxy \
  uv run --directory ~/ple/kit python -m kit check ~/ple/agentple --env-file ~/ple/kit/local.env --cancel-test

# 跑一个 dev 任务（默认写 ~/ple/kit/runs/<name>-<时间>/；加 --out 可写到 experiments/）
cd ~/ple/kit && env DOCKER_CONFIG=/home/wt197/.docker-noproxy \
  uv run python eval/run.py --url ws://127.0.0.1:8765 --name my-run \
  --model openai-compatible/deepseek-v4.1-flash-1017 \
  --tasks fire-test-validation-memo --env-file ~/ple/env/judge.env
```

## 6. 改动后应该验什么

| 改动 | 最低验证 |
|---|---|
| 纯 Python 逻辑（stages/requirements/audit/check/history） | `unittest` + 相关的 phase hook 测试 |
| 工具/协议/模型/provider | `kit check`（含 smoke、mcp、cancel） |
| 提示词/阶段/自检行为 | 单任务 `eval/run.py`，看 `serve.err` 的 phase/selfcheck 事件与 `grade.json` 逐条变化 |
| 任何"是不是更好"的判断 | 同一任务同一模型 ≥3 次，比较**逐条加权分**，不要用单次总分（单次波动可达 ±0.2） |

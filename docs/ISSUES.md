# 现状与问题清单

对照赛事要求（`kit check` 的 ready 判定 + `docs/artifacts.md` + `docs/rules.md`）逐项核对。
最后更新：2026-11-30。行号的依据是 `~/ple/kit/kit/check.py`。

## 0. 一句话结论

harness 本体（协议、工具、阶段、压缩、自检、审计）已经能跑真任务并在 rubric 任务上拿到分，
但**离"可提交"还差三项硬性条件**，另有**一个策略缺口**（checks 类任务没有优化阶段）。

## 1. 提交合规：三个 blocker

| 要求（来源） | 现状 | 怎么修 |
|---|---|---|
| `model_api` 必须是 `google-cloud/<id>`（`check.py:991 r.unready = "own-model"`） | `openai-compatible/qwen3.8-flash`（本地 token-plan） | Stage 2 切一个赞助模型；同时确认该模型与我们用 OpenAI Chat Completions 的调用方式兼容（8 个赞助模型都支持） |
| 必须提交 `artifacts/`（`docs/artifacts.md`） | **不存在**，且 `.gitignore` 里有 `artifacts/` | 从 `.gitignore` 删掉 `artifacts/`（保留 `runs/`）；用 `eval/run.py` 生成后 `git add`。注意：整个 `artifacts/` 被 git 忽略时 kit 直接 refused，临时可用 `git add -f artifacts` |
| 工作区必须干净（`check.py:1130 uncommitted`） | 当前干净 | 每次导出 artifacts 后立刻提交 |
| 单文件 ≤95 MiB、`artifacts/` ≤512 MiB / ≤10000 文件 | 未测（全量导出后才知道） | 导出后先跑 `uv run python -m kit artifacts <entry>` 看体积警告 |
| 仓库（含历史）≤1 GiB；artifacts 每次进历史 | .git 目前 1.9 MiB | 反复跑 dev 会累积；必要时 squash 旧提交 |
| 许可证 Apache-2.0/MIT | Apache-2.0 ✓（已与 GitHub 初始 commit 合并并保留我们的） | — |
| 不得含 API key | 已扫描 tracked 文件：无真实 key（README 里只有占位 `MODEL_API_KEY=...`）；`kit/local.env` 在仓库外 ✓ | — |
| `model_api` 必须与实际调用一致 | 目前一致（都是 qwen3.8-flash） | 切模型时两处一起改：`submission.yaml` 与启动脚本 |

## 2. harness 能力缺口（按预计分数收益排序）

| # | 缺口 | 证据 | 建议 |
|---|---|---|---|
| 1 | **checks 类没有优化阶段**。规则是 `s = 0.4p + 0.6·G·O'`，现在模型做到"合规"就收尾，`O'` 那 0.6 基本白拿 | `docs/rules.md` 计分式；dev 12 个 checks 任务 + 3 个 checks-judge（占 41%） | 在 write 之后加 `optimize` 阶段：检测到"合规版本已存在 + 指令含 lowest cost / minimize / bound"时，要求在保持全部硬约束下降低目标值，并复跑自检确认没破坏约束 |
| 2 | **逐项处置缺失**：`#23` 类判定（"哪些 checklist 项仍未关闭，2/3/4/5/7/9/10"）只拿到 0.2–0.3 | `fire-test-validation-memo` 的 `grade.json`：48 条里 #23 权重 10、credited 0.2–0.3；#3/#22/#37/#38 两个模型都 0 | 审计流程再加一条：清单类对象要**逐项**给 closed/open + 依据，不许概括 |
| 3 | **本地短 run 触发不到关键阶段**：阶段阈值是预算的 50%/75%/90%，本机 `MAX_TASK_SEC=900` 时自检、审计 verify、final 常常不触发 | smoke-wrap 那轮只有 `build` 一个 phase 事件，无 selfcheck；真实 6h 任务才会全触发 | 本地验证时用 `~/ple/env/run_agentple_phases.sh`（阈值压到 0.15/0.30/0.50）；**不要把压缩阈值写进 `submission.yaml`** |
| 4 | **自检的内容级检查依赖任务容器里的库**：`python-docx`/`openpyxl`/`ifcopenshell`/`pdfplumber` 缺任何一个就降级成 `inspection: unavailable`（不误报，但也查不出内容问题） | `check.py` 的 ImportError 分支；serve 镜像只有 pydantic-ai/websockets/pillow | 保持降级不误报是对的；可在提示里明示"哪些格式本任务无法自检"，让模型改用 `bash` 自己查 |
| 5 | **压缩与收尾抢时间**：二级总结是一次模型调用（`COMPACT_MODEL_TIMEOUT=90s`），长任务末尾若频繁压缩会挤掉交付时间 | `COMPACT_MIN_TIME_LEFT=240s` 已有护栏，但只有一道 | 加"最后 30 分钟禁止二级总结"的硬门（只做一级裁剪） |
| 6 | **单次命令 600 s、无后台/PTY**：`bash` 上限 `BASH_MAX_SEC=600`，`exec` 是同步一次性 | `tools/handlers/shell.py`、协议无 PTY | 对大计算给范式：`nohup … &` + 轮询 `tail` 文件（prompt 里可加一句） |
| 7 | **MCP 检索朴素**：`mcp_search` 只是 name/description 的 token 命中打分 | `tools/handlers/mcp.py::_score` | catalog 大时给 `mcp_list_tools` 加分页/截断；或按 server 先筛 |
| 8 | **无预算分配**：探索与收尾都用同一个模型、同一 `max_tokens` | `lifecycle._model_settings` | 可选：收尾阶段降 `max_tokens`；或按阶段切模型（协议允许声明一个模型，暂不建议） |
| 9 | **缺端到端回归基线**：158 个单测全是离线（假 session / TestModel），没有"固定任务 + 固定模型的最小 e2e 断言" | `tests/` 目录 | 加一个可选的慢测试：`run_task.sh` 跑 fire-test，断言 `grade.json` 里 #37/#38 从 0 变正（需要网络与 judge，放 CI 外） |
| 10 | 12 个工具的 prompt 成本未量化：每步附 `[budget]`+`[phase]`+要求清单+`[audit]`+`Self-check` | `context/compaction.py` 的注记拼装 | 量一次每步注记的 token 占比；必要时把清单/审计改成"仅阶段边界出现" |

## 3. 本机环境限制（不是代码问题，但决定我们能验证到哪一步）

| 限制 | 影响 | 应对 |
|---|---|---|
| 内存 **7 GB**，任务要 4 / 8 / 12 GB | 5 个任务（4 GB）能跑；其余会 OOM 或极慢 | 全量跑分批做，8/12 GB 任务只在有更大机器时跑 |
| 无 `gcloud` / Vertex 代理 | 无法本地跑 8 个 `google-cloud/*` 模型 | 用 token-plan 的 deepseek/qwen 近似做行为验证；模型能力结论要标注来源 |
| HuggingFace 不可达 | 只能用缓存的任务版本（`e0c21fa`） | 与 `dev_set.yaml` 的 `tasks_revision` 对得上就行 |
| GitHub 直连偶发 TLS 断 | push 已成功一次，`ls-remote` 偶有失败 | 失败重试；必要时走 Windows 代理 |

## 4. 建议的下一步顺序

1. **切模型 + 打开 artifacts**：`submission.yaml` → `google-cloud/<id>`；`.gitignore` 去掉 `artifacts/`；
   用一次全量 dev run 产出 `artifacts/` 并提交 → 跑 `kit check` 直到 `ready to submit`。
2. **补 checks 优化阶段**（收益最大，41% 任务），用 deepseek 在 2–3 个 checks 任务上 A/B。
3. **补逐项处置**（吃 #23 那类权重）。
4. **量化 prompt 注记成本**，决定清单/审计的注入频率。

## 5. 附：全量 dev run 的现状

本机跑全量 29 个任务：串行、每个最多 15 分钟（`MAX_TASK_SEC=900`），新任务还要先构建 1.17 GB 的
世界镜像。**预计数小时**，且 8/12 GB 的任务会失败。跑法：

```bash
# 1. 起 harness（deepseek，900s 上限）
bash ~/ple/env/run_agentple_ds_on.sh &
# 2. 全量
cd ~/ple/kit && env DOCKER_CONFIG=~/.docker-noproxy uv run python eval/run.py \
  --url ws://127.0.0.1:8765 --name full-dev \
  --model openai-compatible/deepseek-v4.1-flash-1017 \
  --env-file ~/ple/env/judge-ds.env --out ~/ple/experiments/full-dev
```

分批更实际：先跑 5 个 4 GB 任务，再逐个跑 8 GB 任务（观察是否 OOM），12 GB 的留给大机器。

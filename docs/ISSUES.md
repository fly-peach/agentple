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

## 6. 本机跑评测的三个坑（都踩过了，已形成脚本）

| 坑 | 症状 | 解法 |
|---|---|---|
| env 文件缺 `HF_ENDPOINT` / `HF_HUB_OFFLINE` | `eval/run.py` 在预检里调 `huggingface_hub.dataset_info()`，直连 huggingface.co 且无超时 → **静默卡死十几分钟**（日志里一个字都没有） | env 文件里加 `HF_ENDPOINT=https://hf-mirror.com`、`HF_TOKEN=…`、`HF_HUB_OFFLINE=1`（现在 `~/ple/env/judge*.env` 都有） |
| 任务缓存是 `/mnt/e` 的 9p 路径（33,431 个文件，967 MB） | 预检会遍历缓存查符号链接（`has_link`）、再逐任务算 `tree_sha256`；走 9p 每个 lstat 都要几毫秒 → 全量预检要 **十几分钟**，期间无输出 | 用 `--tasks-dir <缓存>/<commit>/tasks` 跳过 hub 查询；想更快就把任务复制到 WSL 原生盘再指过去（9p 复制 967 MB 也很慢，一次性的） |
| 后台启动看不到输出 | `setsid nohup … > log` 时 Python 缓冲，日志长时间为 0 字节，容易误判成卡死 | `python -u` + `PYTHONUNBUFFERED=1`；要诊断就设 `PYTHONFAULTHANDLER=1` 然后 `kill -ABRT <pid>`，栈会写进日志 |

诊断命令（`kill -ABRT` 后读日志）就是这么定位到上面两个坑的：

```
Fatal Python error: Aborted
  …
  File "/home/wt197/ple/kit/eval/run.py", line 747 in latest_revision     ← 坑 1
  File "/home/wt197/ple/kit/eval/run.py", line 660 in has_link           ← 坑 2
```

## 7. 全量 dev run 的标准做法

```bash
bash ~/ple/env/run_agentple_ds_on.sh &        # harness（deepseek，MAX_TASK_SEC=900）
bash ~/ple/env/dev_run.sh start               # 29 个任务，带 --tasks-dir / HF_OFFLINE
tail -f ~/ple/env/full-dev.log
bash ~/ple/env/dev_run.sh stop                # 中途停
```

- trace 落在 `~/ple/experiments/full-dev/<task>__<id>/`
- 结果表：`~/ple/experiments/full-dev/results.json`、`export.json`
- 单任务调试用 `bash ~/ple/env/run_task.sh <name> <task>`
- 本机限制：4 GB 任务可跑，8 GB 可能 OOM，12 GB 跑不了（内存 7 GB）

## 8. 第一批实测（本机，deepseek-v4.1-flash + 缺件审计，900 s 上限）

分两批跑完 8 个任务，**全部 status ok、无崩溃、无 OOM**（8 GB 任务在本机也能跑）：

| 任务 | 类型 | 秒 | 分数 | 失败原因 / 备注 |
|---|---|---|---|---|
| `fire-test-validation-memo` | rubric | 517 | **0.760** | 审计流程生效（此前同模型 0.615/0.649） |
| `landscape-sheet-revision` | rubric | 219 | 0.104 | 文档内容不足 |
| `data-hall-mep-routing` | checks | 499 | 0.000 | `ERR_CLASH`（几何硬冲突） |
| `data-hall-mep-routing-offset` | checks | 308 | 0.000 | `ERR_CLASH` |
| `data-center-site-model` | checks | 276 | 0.000 | `EXTRACTION_FAILED: no_buildings`（IFC 里没有 `IfcBuilding`） |
| `wind-diaphragm-shear` | checks | 692 | 0.020 | 见下 |
| `roof-deck-design` | checks | 223 | 0.018 | 见下 |
| `division-26-specifications` | checks | 262 | 0.009 | 同类 |
| `cooling-water-flush-plan` | checks | 357 | 0.025 | 同类 |

### checks 类为什么只有 0.01–0.03：硬约束全破

`roof-deck-design` 的 `metrics.json` 说明得很清楚：

```
mean_p              = 0.214   ← 只满足 21% 的约束
hard_pass_rate      = 0.0     ← 没有任何一项设计通过全部硬约束 → G=0
full_compliance_rate= 0.0
mean_objective      = 0.0
cost                = inf     ← 设计无效到算不出造价
combined_score      = 0.018
```

按 `s = 0.4p + 0.6·G·O'`，**G=0 时上限就是 0.4×p**。所以 checks 类的第一优先级不是"优化目标"，
而是"**先合规**"：p 和 G 上去之后 O' 才有意义。这一条修正了本文档第 2 节第 1 项的顺序。

### 由此得到的三个具体缺口（都能自检，不需要看 grader）

1. **IFC 结构门**：自检只看了 schema 和产品数量，没检查必需实体。`no_buildings` 一条一行代码就能查
   （`by_type("IfcBuilding")`）。凡是交付 IFC 的任务都该查 `IfcProject/IfcSite/IfcBuilding/IfcStorey`。
2. **交付物 schema 门**：这些任务要的是 `submission.zip` 里的 CSV/XLSX 台账（列名、单位、行键都有规定，
   模板在任务的 `templates/` 里）。现在完全没校验 → p 只有 0.21。应在 verify 阶段解压、核对列名与行数。
3. **让模型自写约束检查器**：硬约束（净高、间距、重叠 >2 mm、收敛误差）大多写在指令里。可加一条流程：
   把读到的约束写成脚本、对自己的交付物跑一遍、把失败项贴回给模型。这比"再读一遍指令"有效得多。

### 跑批的注意

`dev_run.sh start` 会先删掉上一次的 out 目录，所以**每批要用不同的 out**（或跑完立刻归档），
否则前一批 trace 会被覆盖（第一批就是这样丢的，分数仍在上面这张表里）。

## 9. 已实施：schema 门、IFC 结构门、约束自检脚本（附实测）

对应第 8 节那三条缺口，都已落地（commit `1386b5d`、`5195fc6`、`6d93fca`）：

| 能力 | 位置 | 行为 |
|---|---|---|
| IFC 结构门 | `check.py` 的 `.ifc` 分支 | 报 `IfcProject/IfcSite/IfcBuilding/IfcBuildingStorey` 计数，缺任一项 → `FAILED: the model has no IfcBuilding …` |
| 归档成员表 | `check.py` 的 `.zip` 分支 | 读出每个 CSV/JSON 的**列名与数据行数**；所有表都空 → `SUSPECT: every table in the archive is empty` |
| 约束自检脚本 | `context/constraints.py` + `check.run(selfcheck_paths=…)` | 指令里出现 ≥3 个带单位的数值 + ≥2 个约束词时，write 阶段要求模型把每条限制写成 `output/.selfcheck.py`（打印 `measured=… limit=… PASS/FAIL`，有 FAIL 就非零退出）；harness 在 write/verify/final 阶段**自己跑这个脚本**并把结果写进注记 |
| 交付物缩水告警 | `context/stages.py` | 记住每个交付物出现过的最大字节数；后续小于一半且原文件 >4 KB → 注记里点名（防止把好文件覆盖成 stub） |
| 自检提前到 write | `compaction._self_check` | 原来只在 verify/final 触发（本地 900 s 预算根本到不了），现在 write 阶段就开始 |

### 实测（deepseek-v4.1-flash，生产阶段阈值 50/75/90%）

| 任务 | 改前 | 改后 | 说明 |
|---|---|---|---|
| `roof-deck-design` | 0.018 | **0.084** | `mean_p` 0.214 → 0.458；`hard_pass_rate` 仍 0（还没全过） |
| `wind-diaphragm-shear` | 0.020 | **0.047** | 同为 checks 类 |
| `fire-test-validation-memo` | 0.760 | （未受影响的 rubric 任务） | 审计流程 |

结论：checks 类的分数主要由 `p`（约束满足率）决定，把"逐条核对约束"写进流程后 p 翻倍；`G`（全部硬约束通过）
仍未达到，这是下一层难点——需要模型自己写出可执行的约束检查并在交付前迭代。

### 两个必须记住的实验陷阱

1. **压缩阶段阈值只能验机制，不能看分数**：`STAGE_FINAL_AT=0.50` 会让模型在半程就被告知"停止探索"，
   `roof-deck-design` 因此从 0.084 掉到 0.008。分数对比必须用生产阈值（`run_agentple_ds_on.sh`）。
2. **最终交付物可能与自检时不同**：`data-center-site-model` 最后留下的 `model.ifc` 只有 1098 字节、
   一个 IFC 实体都没有，而自检当时报的是 ok——模型在最后一次检查之后把它覆盖了。所以有了"缩水告警"，
   但**真正保险的是在 final 阶段反复自检**（生产预算下 final 是最后 10%，每 30 s 一次）。

## 10. 关键修正：阶段注记要"事件驱动"，不能只按预算百分比

第 9 节上线后仍然没看到约束自检生效，原因是**触发时机**：阶段阈值是预算的 50/75/90%，而
`roof-deck-design` 在这个 harness 上 235 秒就跑完了（900 秒预算的 26%）——**write 阶段根本没到**，
于是要求清单、缺件审计、约束自检、自检脚本全都没播，整个 run harness 一句话没说。

改成：**只要有命名的交付物落盘，立即升级到 write 阶段的措辞**（`compaction._phase_note` 里的
escalation），仍然保持"每阶段只播一次"的节流。这样 6 小时的真任务会在模型写出第一版时就收到指令，
15 分钟的本地 run 也一样。

### `roof-deck-design` 的逐步收益（同任务、deepseek-v4.1-flash、生产阶段阈值）

| 阶段 | 分数 | `mean_p` | `hard_pass_rate` |
|---|---|---|---|
| 原始 | 0.018 | 0.214 | 0.0 |
| 加 schema/IFC 门 + 约束流程（prose） | 0.084 | 0.458 | 0.0 |
| 自检提前到 write | 0.118 | 0.542 | 0.0 |
| **交付物出现即升级 write + `save_selfcheck` 工具** | **0.159** | **0.631** | 0.0 |

`mean_p` 从 0.214 抬到 0.631（3×），分数从 0.018 到 0.159（8.8×）。上限仍受 `G=0` 限制
（`s ≤ 0.4·p`），所以下一步是让**每一个**硬约束都过。

### 仍未被模型使用的东西（证据）

`save_selfcheck` 在最近一次 run 里只被调用 1 次，`output/.selfcheck.py` 没有出现在交付物里。
也就是说"让模型自己写约束检查器"这条路在 deepseek-v4.1-flash 上不可靠；harness 侧能做的机械检查
（IFC 结构、归档成员表、脚本可执行、缩水告警）才是稳定收益来源。

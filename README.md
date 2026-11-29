# agentple

A pydantic-ai agent harness for **Physical-Engineering's Last Exam (PLE)**.

It speaks the PLE serve protocol through the official `taskbridge.py` (vendored
unchanged) and runs a pydantic-ai `Agent` whose tools act inside the task
container over `taskbridge.Session` frames. The agent loop follows codex:
shell + file tools, a plan the model maintains, an image reader for drawings, a
token/wall-clock budget it is reminded of, and automatic context compaction.

## Layout

How a task actually runs, end to end (kit → containers → protocol → tools →
verifier → judge), and which file owns which step: [`docs/EXECUTION.md`](docs/EXECUTION.md).

The module split mirrors `codex-rs/core`:

```
serve.py              # taskbridge.run(solve) entry point
taskbridge.py         # official PLE serve-protocol plumbing (vendored)
agentcore/
  lifecycle.py        # builds the agent, runs it under the deadline   (codex: session/)
  provider.py         # MODEL_* env -> OpenAI-compatible model        (codex: model-provider)
  config.py           # env settings                                  (codex: config/)
  usage.py            # per-response usage frames
  obs.py              # JSON step log (stderr + protocol log frame)  (codex: core/src/rollout.rs)
  imaging.py          # detect / crop / downscale images              (codex: utils/image)
  truncation.py       # head-tail output clipping                     (codex: utils/output-truncation)
  context/
    estimate.py       # cheap token estimates                         (codex: compact_token_budget.rs)
    history.py        # deterministic history trimming                (codex: context_manager/normalize.rs)
    stages.py         # phase schedule + deliverable probe            (codex: context/rollout_budget.rs)
    compaction.py     # ContextManager capability: trim + summarise   (codex: compact.rs)
    budget.py         # per-request time/context reminder              (codex: context/token_budget_context.rs)
  prompts/
    instructions.py   # template loading and rendering                (codex: prompts/)
    templates/        # system.md, engineering.md, budget.md, compaction.md, summary_prefix.md
  tools/
    registry.py       # the model-facing tool list                    (codex: tools/registry.rs)
    runtime.py        # per-task deps shared by handlers              (codex: tools/context.rs)
    handlers/
      shell.py        # bash                                          (codex: handlers/shell_spec.rs)
      files.py        # read_file / write_file / edit_file
      patch.py        # apply_patch (envelope, multi-hunk)            (codex: handlers/apply_patch*.rs)
      view_image.py   # view_image (crop/zoom)                        (codex: handlers/view_image*.rs)
      plan.py         # update_plan (step + status)                   (codex: handlers/plan*.rs)
      checklist.py    # save_checklist: the requirements list
      verify.py       # verify_deliverable: structural self-check
      summary.py      # set_summary (PLE-specific)
      window.py       # get_context_remaining / new_context_window    (codex: handlers/get_context_remaining*.rs)
      mcp.py          # mcp_list_servers / list_tools / search / call (codex: handlers/mcp.rs, tool_search*.rs)
tests/                # stdlib unittest, no network, no Docker
submission.yaml       # name / model_api / install / serve / env
requirements.txt      # pinned runtime deps
```

## Design notes

- **Tools act through the protocol**: every container action is an `exec`,
  `read_file`, `write_file` or `http` frame, so the harness never touches the
  task container directly. At most eight actions are in flight, as PLE requires.
- **One model path**: all sponsored models and the local token-plan model are
  reached through the OpenAI-compatible endpoint in `MODEL_BASE_URL`, so
  switching `model_api` needs no code change.
- **Multimodal**: `read_file` returns a raster drawing *as a picture*, and
  `view_image` crops and zooms it server-side, so fine print is readable without
  a shell round trip. The model profile advertises image input so the image is
  never silently dropped.
- **Deadline-aware**: tools clamp command timeouts to the remaining budget and
  append `[N min left]`; a request-scoped reminder carries the phase; the run is
  wrapped in a timeout that reserves `WRAP_UP_SEC` for the final answer;
  `set_summary` preserves progress if the run is cut off anyway.
- **Context-aware**: history is trimmed deterministically at `COMPACT_AT` and
  summarised by the model at `COMPACT_HARD_AT`, always keeping the task
  statement; `get_context_remaining` and `new_context_window` let the model
  manage this itself.
- **Phase-aware**: the run is scheduled the way the benchmark asks for it. The harness tracks the
  budget fraction, probes the container for the deliverables the instruction names, and tells the
  model which phase it is in (`build` → `write` → `verify` → `final`) and what is still missing. At
  the write boundary it demands a complete rough file before more exploration, and at the verify
  boundary it restates the checklist the model saved. This is model-independent: the probe is a real
  `exec`, not a suggestion.
- **Record-absence audit**: when the instruction turns on a governing procedure, standard or checklist,
  the write phase asks for an inventory of every record that procedure names, each marked present /
  absent / only-as-output, with what would close it. The criteria no model earned on the dev set were
  exactly those negative findings.
- **Self-checking**: `save_checklist` keeps the requirements in the harness, `verify_deliverable`
  inspects the real file (zip entries, DOCX headings, XLSX sheets, IFC schema, PDF pages) so the
  agent checks what it produced instead of trusting its own success message.
- **MCP on demand**: a task's MCP servers are exposed as four meta-tools
  (`mcp_list_servers`, `mcp_list_tools`, `mcp_search`, `mcp_call`) so a catalog
  of hundreds of tools never floods the prompt.

## Tuning

All knobs are `env:` keys in `submission.yaml` or environment variables; the
defaults suit a six-hour task:

| Key | Default | Meaning |
|---|---|---|
| `MAX_OUTPUT_TOKENS` | 32000 | Max tokens per model response |
| `REQUEST_TIMEOUT` | 300 | Seconds before a stalled model request is abandoned and retried |
| `MODEL_REQUEST_TIMEOUT` | 600 | Wall-clock deadline for one request including every retry |
| `MODEL_MAX_ATTEMPTS` | 5 | Attempts for a transient model error |
| `WRAP_UP_SEC` | 180 | Seconds reserved before the deadline for the final answer |
| `TOOL_OUTPUT_CHARS` | 20000 | Character budget per tool result |
| `MAX_CONCURRENCY` | 8 | Concurrent action frames (PLE limit) |
| `MAX_MODEL_REQUESTS` | *(unset)* | Request cap; unset means no cap |
| `COMPACT_AT` | 0.72 | Context fraction that triggers a deterministic trim |
| `COMPACT_HARD_AT` | 0.88 | Context fraction that triggers a model summary |
| `COMPACT_KEEP_TURNS` | 6 | Recent turns kept verbatim |
| `COMPACT_MIN_TIME_LEFT` | 240 | Do not compact with less time than this left |
| `CONTEXT_WINDOW` | 131072 | Context window advertised for the model |
| `STAGE_WRITE_AT` | 0.50 | Budget fraction at which a complete rough deliverable is demanded |
| `STAGE_VERIFY_AT` | 0.75 | Budget fraction at which the checklist is restated and verified |
| `STAGE_FINAL_AT` | 0.90 | Budget fraction at which exploring stops |
| `PROBE_MIN_SEC` | 30 | Re-probe interval while the final phase repeats |
| `REQUIREMENTS` | 1 | Inject the requirement list derived from a prose instruction |
| `REQUIREMENTS_MIN` | 4 | Shortest derived list worth injecting (a short one narrows the model) |
| `RECORD_AUDIT` | 1 | Require a record inventory (present/absent/only-as-output) when the instruction turns on a procedure |
| `CHECK_RUN_PY` | 1 | Execute a Python deliverable in a scratch directory during the self-check |
| `LOG_STEPS` | 1 | One JSON line per model/tool/phase event on stderr and on the protocol |
| `MAX_TASK_SEC` | *(unset)* | Self-imposed cap for fast local iteration |

## Local run

Every run leaves three logs worth knowing about: the harness's own events in
`~/.cache/plebench/<entry>/serve.log` (one JSON line per model/tool/phase when
`LOG_STEPS=1`), the protocol frames the harness sent in
`runs/<run>/attempt1/jobs/dev/<task>/agent/<name>.txt`, and the trial lifecycle in
`harbor.log` / `trial.log` next to it.

Kit and eval runs need the Docker build proxy disabled, otherwise the build
container receives an unreachable proxy from `~/.docker/config.json`:

```bash
export DOCKER_CONFIG=/home/wt197/.docker-noproxy    # an empty dir

# from the competition kit checkout (google-research/ple):
uv run python -m kit check ~/agentple --env-file local.env --cancel-test

# offline unit tests (no network, no Docker):
~/agentple/.venv/bin/python -m unittest discover -s tests -t .

# run one dev task (host-debug, no rebuild):
MAX_TASK_SEC=900 MODEL_BASE_URL=... MODEL_API_KEY=... MODEL_NAME=qwen3.8-flash PORT=8765 \
  ~/agentple/.venv/bin/python ~/agentple/serve.py &
uv run python eval/run.py --url ws://127.0.0.1:8765 --name agentple \
  --model openai-compatible/qwen3.8-flash --tasks data-hall-mep-routing --env-file local.env
```

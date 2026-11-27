# agentple

A pydantic-ai agent harness for **Physical-Engineering's Last Exam (PLE)**.

It speaks the PLE serve protocol through the official `taskbridge.py` (vendored
unchanged), and runs a pydantic-ai `Agent` whose tools act inside the task
container over `taskbridge.Session` frames.

## Layout

```
serve.py            # taskbridge.run(solve) entry point
taskbridge.py       # official PLE serve-protocol plumbing (vendored)
agentcore/
  lifecycle.py      # builds the agent, runs it under a deadline, reports usage
  provider.py       # MODEL_* env -> OpenAI-compatible model (works for all models)
  prompts.py        # engineering system prompt
  tools.py          # bash / read_file / write_file / edit_file / set_summary / update_plan
  mcp.py            # task MCP servers as mcp_list_servers / mcp_list_tools / mcp_call
  config.py         # env settings
submission.yaml     # name / model_api / install / serve / env
requirements.txt    # pinned deps
```

## Design notes

- **Tools act through the protocol**: every container action is an `exec`,
  `read_file`, `write_file`, or `http` frame, so the harness never touches the
  task container directly.
- **One model path**: all sponsored models and the local token-plan model are
  reached through the OpenAI-compatible endpoint in `MODEL_BASE_URL`, so
  switching `model_api` needs no code change.
- **Deadline-aware**: tools clamp command timeouts to the remaining budget and
  append "[N min left]" notes; `set_summary` preserves progress if the run is
  cut off; the run is wrapped in a timeout just before the task deadline.
- **MCP on demand**: a task's MCP servers are exposed as three meta-tools so a
  catalog of hundreds of tools never floods the prompt.

## Local run

```bash
# from the competition kit checkout (google-research/ple):
uv run python -m kit check ~/agentple --env-file local.env

# run one dev task (host-debug, no rebuild):
MODEL_BASE_URL=... MODEL_API_KEY=... MODEL_NAME=qwen3.8-flash PORT=8765 \
  ~/agentple/.venv/bin/python ~/agentple/serve.py &
uv run python eval/run.py --url ws://127.0.0.1:8765 --name agentple \
  --model openai-compatible/qwen3.8-flash --tasks data-hall-mep-routing --env-file local.env
```
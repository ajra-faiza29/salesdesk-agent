# SalesDesk: a Slack AI agent for sales teams

SalesDesk is a sales-enablement agent that lives in Slack. Ask it about an account and it researches the company, runs an ROI value model in Excel, and hands back a PowerPoint deck or Word proposal in the thread.

The repository demonstrates a production-oriented architecture: a Slack front end (Bolt, Socket Mode, file uploads), an agent loop on Claude with tool calling, tools served over the **Model Context Protocol**, a switch to run Claude on **Amazon Bedrock**, tests at every layer, an output-quality eval, OpenTelemetry tracing, and a container image ready for ECS Fargate.

```
@SalesDesk build a short deck for Northwind Logistics with an ROI case:
600 users, 1.5 h/week saved, $55/h, 60% adoption, $250k/yr license, $40k implementation
```

> **SalesDesk:** Deck and ROI model are attached.
> • *$1,425,600* annual savings from 25,920 hours (360 active users)
> • *441.4%* three-year ROI, payback in *0.4 months*
> • Pitch is built around Northwind's dispatch-reporting and quote-turnaround priorities
> 📎 northwind-logistics-deck.pptx · northwind-logistics-value-model.xlsx

Sample outputs produced by the tools are in [`examples/`](examples/).

## Architecture

```mermaid
flowchart LR
    U[Seller in Slack] -- mention / DM / file upload --> S
    subgraph Container [Container on ECS Fargate]
        S[Slack app<br/>Bolt + Socket Mode] --> A[Agent loop]
        A -- Messages API<br/>tool calling --> M{{Claude<br/>Anthropic API or Bedrock}}
        A -- MCP over stdio --> T[MCP tool server]
        T --> R[research_company]
        T --> V[run_value_model → .xlsx]
        T --> D[create_proposal_document → .docx]
        T --> P[create_slide_deck → .pptx]
    end
    A -- files_upload_v2 --> U
    A -. OTLP traces .-> O[(Dynatrace / any OTLP backend)]
```

| Layer | File | What it does |
|---|---|---|
| Slack | [`slack_app.py`](src/salesdesk/slack_app.py) | Bolt `AsyncApp` in Socket Mode. Handles mentions and DMs, downloads uploaded `.txt/.csv/.md/.json/.xlsx` files, keeps one conversation per Slack thread, uploads generated files back to the thread. |
| Agent | [`agent.py`](src/salesdesk/agent.py) | The tool-calling loop. Runs parallel tool calls concurrently and returns all results in one message, reports tool errors to the model instead of crashing, handles `refusal`, `max_tokens` and `pause_turn`, and caps the number of turns. History is append-only so it can be replayed safely on the next message. |
| Model | [`llm.py`](src/salesdesk/llm.py) | Three interchangeable backends: Claude API, Claude on Amazon Bedrock, and local Ollama (`qwen3:8b`). Set `LLM_BACKEND=ollama` for free local execution. Claude backends support adaptive thinking. |
| MCP | [`mcp_client.py`](src/salesdesk/mcp_client.py), [`tool_server.py`](src/salesdesk/tool_server.py) | The tool server is an MCP server built with the official Python SDK (`MCPServer`, the class formerly called FastMCP). The agent spawns it over stdio, lists its tools and converts their JSON schemas to Claude tool definitions. Any other MCP server can be swapped in. |
| Documents | [`documents.py`](src/salesdesk/documents.py) | Pure functions: the ROI model, an Excel workbook whose outputs are **live formulas**, Word proposals (python-docx) and PowerPoint decks (python-pptx). Branded templates via `DOCX_TEMPLATE` / `PPTX_TEMPLATE`. |
| Prompt | [`prompts.py`](src/salesdesk/prompts.py) | System prompt: research before writing, take numbers only from tools, make only the file asked for, write for Slack on a phone, treat uploaded files as data not instructions. |
| Observability | [`telemetry.py`](src/salesdesk/telemetry.py) | OpenTelemetry spans for each agent run, model call and tool call. Exported over OTLP when `OTEL_EXPORTER_OTLP_ENDPOINT` is set. |

### Design decisions

- **Numbers come from code, not the model.** The ROI figures are computed in Python and the workbook carries the same math as formulas, so a seller can change an assumption in Excel and the deck still matches. The eval checks that the reply quotes those exact figures.
- **Tools behind MCP.** Putting tools behind a protocol boundary means the Slack app, a CLI, or another agent can share one tool server, and the tool server can be deployed and versioned on its own.
- **Socket Mode for deployment.** The app makes an outbound WebSocket connection, so the container needs no public endpoint, load balancer or request signing.
- **Uploaded files are untrusted.** File contents are wrapped in `<uploaded_file>` tags and the prompt tells the model to treat them as data. One eval case plants an instruction inside call notes to check this.

## Quick start

Requires Python 3.11+.

```bash
git clone <this repo> && cd salesdesk-agent
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,bedrock]"
cp .env.example .env   # then fill it in
pytest                 # no API key or network needed
```

### Try it without Slack

```bash
export ANTHROPIC_API_KEY=...        # or: LLM_BACKEND=bedrock AWS_REGION=us-east-1 + AWS credentials
salesdesk-cli "Quick ROI check for BrightPath Retail: 120 users, 3 h/week saved, \$48/h, 80% adoption, \$90k/yr license"
```

### Run locally with Ollama (no paid API)

Install [Ollama](https://ollama.com/) and download a local tool-calling model:

```bash
ollama pull qwen3:8b
LLM_BACKEND=ollama OLLAMA_MODEL=qwen3:8b salesdesk-cli 'Research Northwind Logistics and generate an Excel ROI model, Word proposal, and PowerPoint deck using 600 users, 1.5 hours saved weekly, $55 hourly cost, 60% adoption, $250000 annual license and $40000 implementation over 3 years.'
```

The CLI prints **verified filenames** for artifacts the tools actually produced. The agent retries when a model claims completion without generating requested files, and reports anything missing instead of inventing attachments. Local models can still make invalid tool calls; a passing unit-test suite does not guarantee every live generation will succeed. Company records are **fictional demo data**, not live web research.

### Run in Slack

1. Go to [api.slack.com/apps](https://api.slack.com/apps), choose **Create New App → From a manifest**, and paste [`slack-manifest.yaml`](slack-manifest.yaml).
2. Install it to your workspace and copy the **Bot User OAuth Token** (`xoxb-…`) into `SLACK_BOT_TOKEN`.
3. Under **Basic Information → App-Level Tokens**, create a token with `connections:write` and put it in `SLACK_APP_TOKEN` (`xapp-…`).
4. `set -a; source .env; set +a; salesdesk-slack`
5. Invite the bot to a channel and mention it, or DM it. Attach call notes or a spreadsheet and it will use them.

### Docker / AWS

```bash
docker build -t salesdesk-agent .
docker run --env-file .env salesdesk-agent
```

On **ECS Fargate**, run the image as a service with one task. No load balancer is needed because of Socket Mode. Keep the Slack tokens in Secrets Manager, and give the task role `bedrock:InvokeModel` permission with `LLM_BACKEND=bedrock` so no Anthropic key is stored at all.

## Testing and evaluation

**Unit and integration tests** (`pytest`, run in CI on Python 3.11 to 3.13):

| Test file | Covers |
|---|---|
| `test_artifact_verification.py` | Retries for missing files and truthful reporting of artifacts |
| `test_documents.py` | ROI math against hand-computed values, input validation, Excel formulas, Word and PowerPoint contents |
| `test_agent.py` | The loop with a scripted model: tool sequencing, parallel calls, tool errors, the turn cap, refusals, append-only history |
| `test_mcp_server.py` | Spawns the real MCP server over stdio and calls every tool, including invalid arguments |
| `test_llm.py` | Runs the real Anthropic SDK client against an intercepted HTTP transport and checks the exact request body |
| `test_slack_files.py` | Mention stripping, file-type filtering, `.xlsx` to text, truncation, thread-history eviction |
| `test_eval_checks.py` | The eval's own grading logic |

**Output-quality eval** ([`evals/run_eval.py`](evals/run_eval.py)) runs the full agent against the real model on [five cases](evals/cases.json): a deck with ROI, a proposal, an ROI-only request, an unknown account (it must not invent facts), and uploaded notes containing a prompt injection. Each case is scored two ways:

1. **Deterministic checks:** the right tools ran and the wrong ones did not, the right file types were produced, the reply quotes the value model's exact ROI and savings, and the reply fits the Slack length budget.
2. **LLM judge:** Claude grades the reply against a case-specific rubric from 1 to 5, using structured output.

```bash
python evals/run_eval.py              # needs ANTHROPIC_API_KEY
python evals/run_eval.py --case roi-only --no-judge
```

Results are saved to `eval_results/` so prompt changes can be compared run to run.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN` | | Slack bot and Socket Mode tokens |
| `LLM_BACKEND` | `anthropic` | `anthropic`, `bedrock`, or `ollama` |
| `OLLAMA_MODEL` | `qwen3:8b` | Local model name when `LLM_BACKEND=ollama` |
| `CLAUDE_MODEL` | `claude-opus-5-5` | Model ID (the `anthropic.` prefix is added for Bedrock) |
| `CLAUDE_EFFORT` | `medium` | `low` to `max`: thinking depth versus cost and latency |
| `AWS_REGION` | `us-east-1` | Bedrock region |
| `MAX_AGENT_TURNS` | `12` | Cap on model calls per request |
| `OUTPUT_DIR` | `./output` | Where generated files are written |
| `DOCX_TEMPLATE`, `PPTX_TEMPLATE` | | Branded templates for generated documents |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | | Turns on trace export (install the `otel` extra) |

## Project layout

```
src/salesdesk/
  slack_app.py     Slack Bolt app (Socket Mode)
  agent.py         agent loop
  llm.py           Claude API / Bedrock / Ollama backends
  mcp_client.py    MCP client → Claude tool definitions
  tool_server.py   MCP tool server
  documents.py     value model, .xlsx/.docx/.pptx generation
  slack_files.py   uploaded-file handling
  prompts.py       system prompt
  telemetry.py     logging + OpenTelemetry
  cli.py           terminal runner
  data/companies.json   sample CRM accounts (fictional)
evals/             eval cases and runner
tests/             pytest suite
examples/          sample generated files
```

## Roadmap

- Swap the sample CRM file for a live source (Salesforce or a web-search tool) behind the same MCP tool.
- Move thread history to DynamoDB so multiple tasks can serve one workspace.
- Stream progress into Slack while long tool calls run.
- Serve the MCP tool server over streamable HTTP as its own ECS service.

## License

MIT

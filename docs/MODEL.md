# The Rio-9B model: training and results

This is about the model. For the app, see the [readme](../README.md). The commands run from the project's top folder.

*Made by Arcsteel Reactor Studios.*

Rio is an AI assistant made by Arcsteel Reactor Studios, built by fine-tuning the open-source
**Qwen3.5-9B** (9 billion parameters). Quantized to Q4_K_M (~5.6 GB) it runs entirely on a PC
with an 8 GB graphics card. It can use 11 real tools, decides on its own when to use them, chains and parallelizes
calls, recovers from tool errors, and writes, tests and fixes its own code.

**Personality: it double-checks.** Rio tests code it writes (the examples plus edge cases of its own, as asserts),
fixes what fails and re-runs the tests, and never says code works or a project is built until it has seen the
tests pass. Its answer says what it tested, and says plainly when something could not be checked.

| Tool | What it does |
|---|---|
| `calculator` | exact arithmetic (safe AST evaluator, no `eval`) |
| `run_python` | runs Python in `workspace/` (30 s timeout) |
| `web_search`, `fetch_url` | live web search (DuckDuckGo/Bing/Google fallback) and page reading |
| `get_current_datetime` | clock in any IANA timezone |
| `get_weather` | current weather + 3-day forecast (Open-Meteo, no API key) |
| `list_files`, `read_file`, `write_file` | file access confined to `workspace/` |
| `save_memory`, `recall_memory` | long-term memory across chats (`memory.json`) |
| `delegate_task` | runs a **sub-agent** (same tools, fresh context) on one task; several calls run in parallel |
| `server__tool` | every tool of your **MCP servers** (Claude Desktop's `claude_desktop_config.json` + `rio_mcp.json`) |

Tool calls made in the same turn run **in parallel**.

## Run it

```powershell
.\start_rio.ps1          # web UI at http://127.0.0.1:7860
.\start_rio.ps1 -Cli     # terminal chat
```

### Rio inside Claude Code

```powershell
.\start_rio_code.ps1                          # Claude Code, but the model is Rio (local, free)
.\start_rio_code.ps1 -p "make the tests pass"  # one-shot
```

This starts llama-server with Rio on port 8095 (Anthropic-compatible `/v1/messages`) and runs `claude`
against it with Bash, Read, Edit, Write, Glob, Grep, WebFetch and Agent (sub-agents), the tool set Rio was
trained on. The main model, the background model and the sub-agents are all Rio. Settings apply to that process
only and are restored afterwards. Your normal `claude` is unchanged.

`start_rio.ps1` starts the llama.cpp server with `models/gguf/rio-9b-q4_k_m.gguf` (thinking mode off: Rio
answers directly and does its checking with tools) and then the UI.
It clears your global `LLAMA_ARG_*MOE*` variables **for that process only**: they are meant for MoE
models and stop dense models like Rio from loading.

## How Rio was trained

```
agent/tools.py ─┬─> data/build_skeletons.py   2,430 tool-use conversations; every tool call correct by
                │                              construction; results real (calculator, Python, web) or
                │                              simulated in the exact real output format
                ├─> data/distill.py            base model writes the final answers from the tool results;
                │                              answers that are cut off, call tools where they shouldn't, or
                │                              miss the true result are rejected
                ├─> data/code_rft.py           coding: base model solves MBPP + OpenCodeInstruct problems as
                │                              an agent (write -> test with run_python -> fix); only solutions
                │                              that pass the HIDDEN unit tests are kept
                ├─> data/build_delegate.py     sub-agents: 2-3 independent tasks with exact answers -> parallel
                │                              delegate_task calls; every sub-agent really runs and must find
                │                              the true number, and so must the combined answer
                ├─> data/build_cc.py           Claude Code: 362 sandbox projects (bug fixes and implementations
                │   tools/cc_harness.py        checked by tests, code exploration, parallel sub-agents, shell);
                │   tools/run_cc.py            the REAL `claude` CLI is run against a harness that plays the
                │   data/cc_to_train.py        model: correct tool calls are scripted, final answers come from the
                │                              base model and are fact-checked; prompts are rendered by
                │                              llama-server itself, so training text = what Rio sees in Claude Code
                ├─> data/build_identity.py     who Rio is (made by Arcsteel Reactor Studios), how it works (tests,
                │                              fixes, only claims "done" after seeing it pass), under any system
                │                              prompt; live facts come from its tools, not its memory
                ├─> data/prepare.py            + ~700 Hermes function-calling chats -> train/val split
                └─> data/subset.py             the slice a free T4 can train on the 9B in a few hours
                                               (data/train_9b.jsonl)
data/rio_template_qwen35.jinja
                 Qwen3.5's chat template, patched to accept the second system message Claude Code sends
                 (the stock one raises an error); baked into the GGUF
tools/colab_run.py + data/colab/*.sh + data/colab_worker.py + data/kaggle/
                 4-bit QLoRA (fp16) on a free Kaggle T4 (30 GPU h/week; Colab works too), driven from this PC
                 through a key-protected worker. A full checkpoint is saved every 15 min and copied to this PC
                 (`sync`), so if the notebook stops, the run continues on the next one (`--resume`). Training uses
                 the first GPU; the second serves Rio. export.sh merges the LoRA one weight shard at a time (the
                 16-bit 9B does not fit a T4), builds the GGUF and quantizes to Q4_K_M
data/code_rft.py --source self_rft
                 self-improvement round: the trained Rio-9B solves new problems; only answers it tested itself AND
                 that pass hidden tests are kept, and round 2 trains on them (`train --round2`)
modal_train.py   alternative for the earlier 4B: LoRA on a Modal H100, time-capped to a ~$1 budget
train.py         the training script (loss on assistant turns only, logits computed in chunks only where supervised,
                 so 8k-token Claude Code transcripts fit on a T4; resumable). Also runs locally (QLoRA).
```

Key ideas:
* **Correct-by-construction tool calls + self-distilled answers.** The model learns *when* and *how* to call
  tools from perfect examples, while its answers stay in its own natural style, which was meant to protect
  general skills (the results below show where that did not hold).
* **Rejection-sampling fine-tuning for code.** Rio trains only on its own verified successes, which builds the
  write -> test -> fix habit. A solution is kept only if the model ran its own asserts on it AND it passes hidden
  tests. During generation a hint told it to test its code; the hint was removed from the saved data (prompt
  distillation), so the trained model tests on its own.
* **Self-improvement ("editing its own weights").** After round 1, Rio-9B generates new attempts and the verified
  ones become round-2 training data, so the weights move toward its own best, checked behaviour. This is
  expert iteration: the model is not rewriting itself while you chat, it is retrained on its own successes.
* **Honest evaluation on held-out data.** `eval/cases.py` holds 59 hand-written tool-use cases that the
  templates never produce (unseen cities, phrasings, multi-step recovery). HumanEval (164 problems) is never
  trained on.

## Results

Rio was compared with the original Qwen3.5-9B and with the larger Qwen4-35B-A3B. All three were Q4_K_M files running in llama.cpp with thinking off and temperature 0.

**In short:** Rio did not clearly beat its base model on any of these tests. It was clearly worse at following exact instructions, at function calling, and at coding when run without a guard against repeated steps.

| Test | Rio 9B | Qwen3.5-9B (base) | Qwen4 35B | Rio compared with base |
|---|---|---|---|---|
| Coding with tools (HumanEval) | 74/164 (45.1%) | **140/164 (85.4%)** | 133/164 (81.1%) | Worse |
| Coding with tools, Rio with a repeat guard | 134/164 (81.7%) | not tested | not tested | No clear difference from base without the guard |
| Function calling (BFCL v3, 500 questions) | 433/500 (86.6%) | **450/500 (90.0%)** | 388/500 (77.6%) | Worse |
| Following exact instructions (IFEval, 300 questions) | 239/300 (79.7%) | **259/300 (86.3%)** | 249/300 (83.0%) | Worse |
| Maths (GSM8K, 300 questions) | 285/300 (95.0%) | 281/300 (93.7%) | **288/300 (96.0%)** | No clear difference |
| General knowledge (MMLU, 500 questions) | 367/500 (73.4%) | 374/500 (74.8%) | **400/500 (80.0%)** | No clear difference |
| Science reasoning (ARC-Challenge, 400 questions) | 378/400 (94.5%) | 374/400 (93.5%) | **380/400 (95.0%)** | No clear difference |
| Coding-agent next step (our own, 15 tasks) | 14/15 | 14/15 | 12/15 | No difference |
| Tool use (our own, 59 tasks) | **58/59 (98.3%)** | 55/59 (93.2%) | 43/59 (72.9%) | No clear difference |

"Worse" means the gap is too large to be chance (exact McNemar test, p < 0.01). Bold marks the highest score, not a proven win.

### What Rio does worse

- **It can get stuck repeating itself.** When a test it wrote is wrong, Rio may send the same code again and again until it runs out of steps. This caused most of its coding failures.
- **It calls tools it doesn't need.** When none of the available tools fitted the question, Rio was right 67% of the time and the base model 81%.
- **It misses exact instructions more often,** such as word limits or required formats.

### Avoiding the repeats

The repeat guard is part of the app running Rio, **not part of this model file**. If you build your own agent with Rio, add the same rule:

1. In the system prompt, say that its own test may be wrong, and that it should never repeat a failed step unchanged.
2. When the same tool call fails in the same way twice, add a note telling it to try something else.
3. On the third time, turn tools off for the next reply so that it gives its best answer.

With this rule, Rio solved 64 of the 87 problems it had got stuck on, and lost 4 of the 74 it had already solved.

### How the tests were run

- These scores are for comparing the three models with each other. They can't be compared with published scores, because most tests used a random sample and the coding test allowed tools and up to 8 steps.
- The coding test used Rio's own system prompt and tools for all three models. Our own two tests were written around what Rio was trained to do, so they favour Rio.
- Some of Qwen4 35B's misses on our own tests were reasonable alternative choices.
- A coding answer was graded on the last code block that defines the requested function.
- For general knowledge and science, Qwen4 35B's replies were started with "Answer:", because it often explained first and ran past the short reply limit.
- Function calling was run one question at a time. The other public tests ran 8 at once, which made Qwen4 35B's answers vary between runs, so its scores are less exact. A smaller check found no such effect on Rio or the base model.
- In the instruction test, failed answers that had been cut off by the length limit were run again with more room.

The raw result files and the training data are not in this repository.

## Re-train or extend

Everything heavy ran on a free Kaggle notebook (GPU T4 x2, Internet on). `data/colab_worker.py` runs there and
`tools/colab_run.py` drives it from the PC: `data/colab/prep.sh` (libraries plus the 9B download), `upload`, `train`,
`sync`, `export` and `download`. `data/kaggle/boot.sh` starts the worker and prints `RIO_SERVER_KEY`, `RIO_WORKER` and
`RIO_GEN_SERVER`; put them in `data/gen_server.env`, which Git ignores. These are the scripts as they were used, not a
polished pipeline. Their packages are in `requirements-training.txt`.

```powershell
.venv\Scripts\python.exe data\build_skeletons.py
.venv\Scripts\python.exe data\distill.py        # needs the base model on llama-server :8091 (see file header)
.venv\Scripts\python.exe data\code_rft.py
.venv\Scripts\python.exe data\build_delegate.py
.venv\Scripts\python.exe data\build_cc.py; .venv\Scripts\python.exe tools\cc_harness.py --scenarios data\cc\scenarios.json --out data\cc\raw.jsonl
.venv\Scripts\python.exe tools\run_cc.py; .venv\Scripts\python.exe data\cc_to_train.py
.venv\Scripts\python.exe data\prepare.py
.venv\Scripts\python.exe -m modal run modal_train.py     # cloud training (or: train.py + export.py locally)
.venv\Scripts\python.exe eval\run_eval.py --label rio      # tool-use eval (needs Rio on :8090)
.venv\Scripts\python.exe eval\humaneval.py --label rio     # coding eval
```

**Add a tool:** write the function and its schema in `agent/tools.py`. Rio already generalizes to new tools
thanks to the Hermes data. To make it expert at the new tool, add a scenario to `build_skeletons.py` and retrain.

## Notes
* Live information: Rio's built-in knowledge is whatever its training data held. It is trained to fetch anything
  current (date and time, news, prices, weather) with its tools instead of answering from memory.
* MCP: Rio starts every server in Claude Desktop's config plus `rio_mcp.json` (same `mcpServers` format; see
  `tools/demo_mcp_server.py` for a tiny example). Set `RIO_NO_MCP=1` to skip them. Claude Desktop's built-in
  connectors live in Anthropic's cloud and are not available to a local model; local MCP servers are.
* `run_python` runs in `workspace/` with a timeout, but it is **not a security sandbox**. It is fine for your
  own use; don't expose the UI to other people.
* Base model: Qwen3.5-9B (Feb 2026; hybrid Gated DeltaNet + attention layers, 262k context) replaced the
  earlier Qwen3-4B-Instruct-2507 for a smarter Rio. Training it needs flash-linear-attention's Triton kernels,
  hence Kaggle/Colab (Linux) rather than this PC; llama.cpp runs it natively. Only 8 of its 32 layers keep a KV cache,
  so long contexts are cheap.
* Datasets: NousResearch/hermes-function-calling-v1 (Apache-2.0), MBPP (CC-BY-4.0), nvidia/OpenCodeInstruct
  (CC-BY-4.0), HumanEval (MIT, eval only).

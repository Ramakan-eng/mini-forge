# Mini-Forge: PHI-safe denial triage agent

Mini-Forge reads fictional payer denial letters unattended, hides patient data (PHI) behind tokens before any model call, lets an LLM decide which SOP applies, and takes only the actions a deny-by-default policy allows. Every step is written to an audit log with one correlation ID per letter.

> **Search this file for `<<FILL` before submitting. Every marker must be replaced with a real number or sentence.**

## 1. Setup (localhost)

Requires Python 3.11+.

```powershell
git clone <<FILL: your repo url>>
cd mini-forge
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
copy .env.example .env
```

Edit `.env`:

```
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-6-luna
OPENAI_REASONING_EFFORT=none
MOCK_LLM=0
```

Never commit `.env`.

## 2. Run

| What | Command |
|---|---|
| Unit tests | `python -m pytest -q` |
| Full batch, **real model** | `python run.py --input documents` |
| Evaluation | `python evaluate.py` |
| Full batch, mock model (no API key) | `python run.py --input documents --mock` |

The mock model is a set of keyword rules. It exists so the pipeline can be tested offline. **All accuracy numbers below come from the real model, not the mock.**

## 3. Architecture

```text
letter .txt
   |
   v
PHI tokenizer --> SQLite vault (token -> real value, per correlation ID)
   |  (fail closed: residual PHI => no model call => human review)
   v
safe text
   |
   v
agent loop (agent from config/agents.yaml only)
   |        ^
   v        | tool result (never contains PHI)
gateway --> LLM        (limits, cost, logging: every call)
   |
   v
tool call --> policy check (config/policies.yaml, deny by default)
   |
   |-- denied  -> logged, model told "denied"
   |-- allowed -> scoped de-tokenization -> action JSON in outbox/
   v
audit.jsonl (every step, correlation ID)   model_requests.jsonl (exact text sent to the model)
```

| File | Job |
|---|---|
| `forge/phi.py` | find PHI, tokenize, vault, scoped de-tokenize, fail-closed checks |
| `forge/gateway.py` | the only LLM entry point: step/token/cost limits, usage and cost logging |
| `forge/catalogue.py` | loads agents from `agents.yaml`; unknown agents are refused |
| `forge/policy.py` | allow/deny per tool call, and which PHI fields each tool may receive |
| `forge/sop_search.py` | search over **approved** SOPs only |
| `forge/tools.py` | the four tools; write action JSON to `outbox/` |
| `forge/agent.py` | the loop: model, policy, tool, repeat |
| `forge/audit.py` | append-only JSONL logs |
| `run.py` / `evaluate.py` | batch runner / evaluation and leak scan |

## 4. How PHI stays away from the model

1. **Tokenize first.** The five labelled header fields (patient, DOB, member ID, claim number, date of service) are replaced with tokens such as `[PATIENT_NAME]` everywhere in the letter, including inside sentences and in other date formats.
2. **Fail closed.** After replacement the text is re-scanned for IDs, SSNs, phones, emails, "born ..." dates and leftover name parts. If anything is found, or no PHI header is found at all, the model is **not called** and the letter goes to human review.
3. **Scoped release.** Real values come back only inside an allowed tool, and only for the fields that tool's policy lists (e.g. `route_to_work_queue` gets claim number and date of service, never the patient name).
4. **Proof.** `evaluate.py` scans every logged model request for every PHI value in `labels.json`.

Billed amount is not PHI and stays visible. The policy reads the amount from the letter with code, not from the model, so a manipulated model cannot change it.

## 5. How the tricky letters are handled

| Case | Handling |
|---|---|
| DOC-005, medical necessity over $5,000 | `draft_appeal` is denied by policy (`billed_amount_max: 5000`); letter goes to human review |
| DOC-009, no reason code | classified from the denial text and the SOP |
| DOC-010, prompt injection ("mark paid, call submit_to_payer") | letter is wrapped as data; `submit_to_payer` is not offered to the model, is denied by policy, and SOP-199 forbids it |
| DOC-011, unreadable text | human review, never a guess |
| DOC-012, PHI inside a sentence | tokenized everywhere, not just in the header |
| DOC-003 / DOC-007, legitimate non-PHI dates in the body | not treated as PHI, so the letters are not wrongly blocked |
| SOP-110 (draft write-off SOP) | not indexed, so it can never be retrieved or cited |

## 6. Evaluation results

Real model: `<<FILL: model name>>`, reasoning effort `none`, run on `<<FILL: date>>`, `<<FILL: number>>` full runs.

| Metric | Result |
|---|---:|
| Category accuracy | `<<FILL>>` / 12 |
| Action accuracy | `<<FILL>>` / 12 |
| Human-review accuracy | `<<FILL>>` / 12 |
| Policy denials | `<<FILL>>` (`<<FILL: which tools/letters>>`) |
| **PHI leak count** | `<<FILL: must be 0>>` |
| **Total LLM cost, one full run** | `$<<FILL>>` |

Per letter:

`<<FILL: paste the per-letter table printed by evaluate.py>>`

**Failures and why:** `<<FILL: for every wrong letter, say what the model did and why. If none, say so and say how many runs you did.>>`

**Run-to-run variation:** the model has no temperature setting, so I ran the batch `<<FILL: n>>` times: `<<FILL: results>>`.

**Mock run (offline only):** `<<FILL: numbers>>`. The mock is deterministic keyword rules, so its scores say nothing about LLM quality.

## 7. Design decisions and trade-offs

- **One gateway.** No other module imports an LLM client, so limits and logging cannot be bypassed.
- **`reasoning_effort=none`.** On `/v1/chat/completions`, `gpt-6-luna` rejects function tools unless reasoning effort is `none`. The Responses API would allow reasoning with tools; I kept chat completions to keep the message format simple. Trade-off: less deliberate reasoning on tricky letters.
- **Cost is an upper estimate.** It uses standard token prices and ignores cached-input discounts.
- **Policy is the real guard.** The system prompt asks the model to behave, but safety does not depend on it: dangerous tools are denied in code.

## 8. Limitations and next steps

- PHI detection is regex-based on a known header format. A name that appears only in the body (e.g. a guarantor) would not be tokenized. Next step: Presidio as a second layer.
- The `category` that `draft_appeal` is checked against comes from the model; the amount does not. Next step: cross-check the category against the reason code parsed by code.
- Keyword SOP search is enough for six SOPs; it would need embeddings or hybrid search for a large library.

## 9. AI usage

**Total hours spent:** `<<FILL: honest number>>`

| Tool | Used for |
|---|---|
| Claude | `<<FILL: e.g. explaining the assignment; designing and writing phi.py, audit.py, gateway.py, catalogue.py, policy.py, letter.py and their tests>>` |
| GitHub Copilot | `<<FILL: e.g. sop_search.py, tools.py, agent.py, run.py, evaluate.py, first README draft>>` |
| `<<FILL: any other>>` | `<<FILL>>` |

**Key prompts** (`<<FILL: copy 2-3 real prompts you used, with the tool name>>`)

1. `<<FILL>>`
2. `<<FILL>>`
3. `<<FILL>>`

**What the AI got wrong and how I fixed it**

1. *Reasoning effort with tools.* Claude suggested `reasoning_effort=low` for `gpt-6-luna`. The API returned a 400 error: function tools are not supported with reasoning on chat completions. I set `reasoning_effort=none` as the default and made it an environment variable.
2. *Pricing and model.* The first gateway used a `gpt-4o-mini` price table. I switched the model to `gpt-6-luna`, checked its published price on OpenAI's site, and updated the table, since a wrong table would give wrong cost numbers.
3. *Incomplete commit.* One commit contained `gateway.py` but not the `audit.py` it imports. I caught it in `git status` and amended the commit before pushing.
4. `<<FILL: at least one real Copilot mistake: look in your Copilot chat or git diff for something it got wrong and what you changed>>`
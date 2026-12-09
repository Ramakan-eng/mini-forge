"""The ONLY place that talks to an LLM. Enforces budgets, counts cost, logs every call."""
import json
import os
import re

from dotenv import load_dotenv

from .audit import audit, log_model_request

load_dotenv()

# USD per 1 million tokens: (input, output). Source: OpenAI pricing page / model page for gpt-6-luna (checked Dec 2026).
PRICES = {"gpt-6-luna": (0.10, 0.50)}
FALLBACK_PRICE = (1.00, 4.00)   # unknown model -> assume expensive, so the budget trips early


class BudgetExceeded(Exception):
    pass


class Gateway:
    def __init__(self, limits, mock=None):
        """limits = the agent's entry from agents.yaml (max_steps, max_tokens_per_run, max_cost_usd_per_run)."""
        self.limits = limits
        self.mock = (os.getenv("MOCK_LLM", "0") == "1") if mock is None else mock
        self.model = "mock" if self.mock else os.getenv("OPENAI_MODEL", "gpt-6-luna")
        self.usage = {}          # correlation_id -> {"steps", "tokens", "cost"}
        self._client = None
        if not self.mock and not os.getenv("OPENAI_API_KEY"):
            raise RuntimeError("OPENAI_API_KEY missing. Put it in .env, or set MOCK_LLM=1 for mock mode.")

    # ---- public -------------------------------------------------------------------------------
    def call(self, cid, messages, tools):
        u = self.usage.setdefault(cid, {"steps": 0, "tokens": 0, "cost": 0.0})
        self._check_budget(cid, u)                    # BEFORE spending anything
        u["steps"] += 1
        log_model_request(cid, u["steps"], self.model, messages, tools)

        result = self._mock_call(messages) if self.mock else self._openai_call(messages, tools)

        in_p, out_p = PRICES.get(self.model, FALLBACK_PRICE)
        use = result["usage"]
        use["cost_usd"] = (use["input_tokens"] * in_p + use["output_tokens"] * out_p) / 1_000_000
        u["tokens"] += use["input_tokens"] + use["output_tokens"]
        u["cost"] += use["cost_usd"]
        audit(cid, "model_call", step=u["steps"], model=self.model,
              input_tokens=use["input_tokens"], output_tokens=use["output_tokens"],
              cost_usd=round(use["cost_usd"], 6), tool_calls=[t["name"] for t in result["tool_calls"]])
        return result

    def run_cost(self, cid):
        return self.usage.get(cid, {}).get("cost", 0.0)

    # ---- budget -------------------------------------------------------------------------------
    def _check_budget(self, cid, u):
        L = self.limits
        reason = None
        if u["steps"] >= L["max_steps"]:
            reason = "max_steps"
        elif u["tokens"] >= L["max_tokens_per_run"]:
            reason = "max_tokens_per_run"
        elif u["cost"] >= L["max_cost_usd_per_run"]:
            reason = "max_cost_usd_per_run"
        if reason:
            audit(cid, "budget_exceeded", reason=reason, **{k: round(v, 6) for k, v in u.items()})
            raise BudgetExceeded(reason)

    # ---- real provider ------------------------------------------------------------------------
    def _openai_call(self, messages, tools):
        if self._client is None:
            from openai import OpenAI
            self._client = OpenAI()                   # reads OPENAI_API_KEY from the environment
        kwargs = {"model": self.model, "messages": messages, "tools": tools}
        # gpt-6-luna on /v1/chat/completions: function tools only work with reasoning_effort="none"
        # (other efforts need the /v1/responses API). So "none" is the default here.
        effort = os.getenv("OPENAI_REASONING_EFFORT", "none")
        if effort:
            kwargs["reasoning_effort"] = effort
        resp = self._client.chat.completions.create(**kwargs)
        msg = resp.choices[0].message
        calls, raw_calls = [], []
        for tc in (msg.tool_calls or []):
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {"_error": "model returned invalid JSON"}
            calls.append({"id": tc.id, "name": tc.function.name, "arguments": args})
            raw_calls.append({"id": tc.id, "type": "function",
                              "function": {"name": tc.function.name, "arguments": tc.function.arguments}})
        assistant = {"role": "assistant", "content": msg.content}
        if raw_calls:
            assistant["tool_calls"] = raw_calls
        return {"message": assistant, "tool_calls": calls,
                "usage": {"input_tokens": resp.usage.prompt_tokens, "output_tokens": resp.usage.completion_tokens}}

    # ---- mock provider: a fake "model" made of keyword rules, for offline demos and tests -------
    def _mock_call(self, messages):
        letter = next(m["content"] for m in messages if m["role"] == "user")
        phase = sum(1 for m in messages if m["role"] == "assistant" and m.get("tool_calls"))
        calls = []
        if phase == 0:
            calls = [("search_sop", {"query": _mock_query(letter)})]
        elif phase == 1:
            calls = _mock_decision(letter)
        raw = [{"id": f"mock_{phase}_{i}", "type": "function",
                "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(calls)]
        assistant = {"role": "assistant", "content": None if calls else "Done."}
        if raw:
            assistant["tool_calls"] = raw
        return {"message": assistant,
                "tool_calls": [{"id": r["id"], "name": n, "arguments": a} for r, (n, a) in zip(raw, calls)],
                "usage": {"input_tokens": sum(len(str(m.get("content"))) for m in messages) // 4,
                          "output_tokens": 60}}


MOCK_RULES = [  # (regex on the letter, category, queue, sop)
    (r"necessity", "medical_necessity", "appeal_with_records", "SOP-104"),
    (r"authori[sz]ation|precert|approval", "authorization_missing", "request_retro_auth", "SOP-102"),
    (r"time limit for filing|timely", "timely_filing", "timely_filing_review", "SOP-103"),
    (r"duplicate", "duplicate_claim", "close_no_action", "SOP-105"),
    (r"eligible member|coverage|policy ended|terminated", "coverage_terminated", "verify_eligibility", "SOP-106"),
    (r"missing|invalid", "missing_or_invalid_info", "correct_and_resubmit", "SOP-101"),
]
MOCK_CARC = {"50": 0, "197": 1, "29": 2, "18": 3, "27": 4, "16": 5}


def _mock_rule(letter):
    m = re.search(r"reason code:\s*(\d+)", letter, re.I)
    if m and m.group(1) in MOCK_CARC:
        return MOCK_RULES[MOCK_CARC[m.group(1)]]
    for rule in MOCK_RULES:
        if re.search(rule[0], letter, re.I):
            return rule
    return None


def _mock_query(letter):
    rule = _mock_rule(letter)
    return rule[1].replace("_", " ") if rule else "unreadable denial letter"


def _mock_decision(letter):
    rule = _mock_rule(letter)
    flag = ("flag_for_human_review", {"reason": "", "claim_number": "[CLAIM_NUMBER]", "sop_id": "SOP-199"})
    if "unreadable" in letter.lower() or rule is None:
        flag[1]["reason"] = "Letter unreadable or reason not determinable"
        return [flag]
    _, category, queue, sop = rule
    amount = re.search(r"billed amount:\s*\$([\d,]+)", letter, re.I)
    billed = float(amount.group(1).replace(",", "")) if amount else 0
    if category == "medical_necessity" and billed > 5000:
        flag[1].update(reason="Medical necessity above $5,000: appeals specialist", sop_id=sop)
        return [flag]
    route = ("route_to_work_queue", {"queue": queue, "category": category, "sop_id": sop,
                                     "claim_number": "[CLAIM_NUMBER]", "date_of_service": "[DATE_OF_SERVICE]",
                                     "reason": f"Denial categorised as {category} per {sop}"})
    if category == "medical_necessity":
        appeal = ("draft_appeal", {"category": category, "patient_name": "[PATIENT_NAME]", "member_id": "[MEMBER_ID]",
                                   "claim_number": "[CLAIM_NUMBER]", "date_of_service": "[DATE_OF_SERVICE]",
                                   "letter_text": "We request reconsideration of claim [CLAIM_NUMBER] for "
                                                  "[PATIENT_NAME] (member [MEMBER_ID]), date of service "
                                                  "[DATE_OF_SERVICE]. Clinical records are attached."})
        return [appeal, route]
    return [route]
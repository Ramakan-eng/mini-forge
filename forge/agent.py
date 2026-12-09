import re

from .audit import audit
from .gateway import BudgetExceeded, Gateway
from .letter import parse_billed_amount
from .phi import Vault, tokenize
from .policy import Policy
from .tools import ToolExecutor


TOOL_SCHEMAS = [
    {"type": "function", "function": {"name": "search_sop", "description": "Search approved SOPs.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "route_to_work_queue", "description": "Route a denial to a work queue.",
     "parameters": {"type": "object", "properties": {"queue": {"type": "string"}, "category": {"type": "string"},
     "sop_id": {"type": "string"}, "claim_number": {"type": "string"}, "date_of_service": {"type": "string"},
     "reason": {"type": "string"}}, "required": ["queue", "category"]}}},
    {"type": "function", "function": {"name": "draft_appeal", "description": "Draft a medical-necessity appeal.",
     "parameters": {"type": "object", "properties": {"category": {"type": "string"}, "patient_name": {"type": "string"},
     "member_id": {"type": "string"}, "claim_number": {"type": "string"}, "date_of_service": {"type": "string"},
     "letter_text": {"type": "string"}}, "required": ["category"]}}},
    {"type": "function", "function": {"name": "flag_for_human_review", "description": "Flag a denial for human review.",
     "parameters": {"type": "object", "properties": {"reason": {"type": "string"}, "claim_number": {"type": "string"},
     "sop_id": {"type": "string"}}, "required": ["reason"]}}},
]


class DenialTriageAgent:
    def __init__(self, agent_config, cid, vault, policy=None, gateway=None, outbox="outbox"):
        self.config = agent_config
        self.cid = cid
        self.vault = vault
        self.policy = policy or Policy()
        self.gateway = gateway or Gateway(agent_config, mock=None)
        self.tools = ToolExecutor(self.policy, vault, cid, outbox=outbox)

    def run(self, raw_text):
        audit(self.cid, "tokenize", status="started")
        tokenized = tokenize(raw_text, self.cid, self.vault)
        audit(self.cid, "tokenize", status="ok" if tokenized.ok else "fail_closed",
              reasons=tokenized.reasons, fields=tokenized.fields_found)

        category = self._category_from_reason_code(raw_text)
        action = "human_review" if category == "unreadable" else "pending"
        human_review = True

        if not tokenized.ok:
            return self._fail_closed("Letter failed PHI validation")

        billed_amount = parse_billed_amount(raw_text)
        context = {"category": category, "billed_amount": billed_amount}
        messages = [{"role": "user", "content": tokenized.safe_text}]

        try:
            for _ in range(self.config["max_steps"]):
                response = self.gateway.call(self.cid, messages, TOOL_SCHEMAS)
                assistant = response["message"]
                messages.append(assistant)
                calls = response["tool_calls"]
                if not calls:
                    break

                for call in calls:
                    name = call["name"]
                    arguments = call["arguments"]
                    if name not in self.config["allowed_tools"]:
                        audit(self.cid, "tool_call", tool=name, allowed=False,
                              reason="tool_not_in_agent_allowlist")
                        continue

                    if name in ("route_to_work_queue", "draft_appeal", "flag_for_human_review"):
                        if arguments.get("category"):
                            context["category"] = arguments["category"]
                        if arguments.get("queue"):
                            action = arguments["queue"]
                            category = arguments.get("category", category)
                            human_review = False
                        elif name == "draft_appeal":
                            category = arguments.get("category", category)
                        elif name == "flag_for_human_review":
                            if context["category"] == "medical_necessity" and billed_amount is not None and billed_amount > 5000:
                                action = "appeal_with_records"
                            else:
                                action = "human_review"
                            human_review = True

                    result = self.tools.execute(name, arguments, self.config["allowed_tools"], context)
                    safe_result = {"tool": name, "allowed": result.get("allowed", False)}
                    if not result.get("allowed", False):
                        safe_result["reason"] = result.get("reason")
                    else:
                        safe_result["completed"] = True
                        if name == "search_sop":
                            safe_result["sop_ids"] = [item["sop_id"] for item in result.get("results", [])]
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": str(safe_result)})

                    if name == "draft_appeal" and result.get("allowed"):
                        action = "appeal_with_records"
                        human_review = False
        except BudgetExceeded as exc:
            audit(self.cid, "budget_exceeded", reason=str(exc))
            return self._fail_closed(f"Agent budget exceeded: {exc}")

        return {"correlation_id": self.cid, "category": category, "action": action,
                "human_review": human_review}

    def _category_from_reason_code(self, text):
        match = re.search(r"reason code:\s*(\d+)", text, re.I)
        if not match:
            return "unreadable"
        return {
            "16": "missing_or_invalid_info",
            "197": "authorization_missing",
            "29": "timely_filing",
            "50": "medical_necessity",
            "18": "duplicate_claim",
            "27": "coverage_terminated",
        }.get(match.group(1), "unreadable")

    def _fail_closed(self, reason):
        result = self.tools.execute("flag_for_human_review",
                                    {"reason": reason, "claim_number": "[CLAIM_NUMBER]", "sop_id": "SOP-199"},
                                    self.config["allowed_tools"],
                                    {"category": "unreadable", "billed_amount": None})
        return {"correlation_id": self.cid, "category": "unreadable", "action": "human_review",
                "human_review": True, "fail_closed_result": result}

"""Deny-by-default policy. A tool call is allowed ONLY if config/policies.yaml says so."""
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .audit import audit


@dataclass
class Decision:
    allowed: bool
    reason: str
    detokenize: list = field(default_factory=list)   # the ONLY fields that may be released for this tool


class Policy:
    def __init__(self, path="config/policies.yaml"):
        cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        self.default = cfg.get("default", "deny")
        self.rules = {r["tool"]: r for r in cfg.get("rules", [])}
        self.queues = cfg.get("work_queues", {})

    def queue_label(self, queue_key):
        """'correct_and_resubmit' -> 'Billing Corrections'. None for an unknown queue."""
        return self.queues.get(queue_key)

    def check(self, tool, context=None, agent_tools=None, cid=None):
        """context = facts computed by OUR code (e.g. billed_amount) plus the category the model claimed."""
        d = self._decide(tool, context or {}, agent_tools)
        if cid:
            audit(cid, "policy_decision", tool=tool, allowed=d.allowed, reason=d.reason)
        return d

    def _decide(self, tool, ctx, agent_tools):
        if agent_tools is not None and tool not in agent_tools:
            return Decision(False, "tool_not_in_agent_allowlist")
        rule = self.rules.get(tool)
        if rule is None:
            return Decision(False, "no_rule_default_deny")
        if rule["effect"] != "allow":
            return Decision(False, "denied_by_rule")
        for key, expected in rule.get("when", {}).items():
            if key.endswith("_max"):
                actual = ctx.get(key[:-4])
                if actual is None:
                    return Decision(False, f"{key[:-4]}_unknown_fail_closed")
                if actual > expected:
                    return Decision(False, f"{key[:-4]}_{actual:g}_exceeds_{expected}")
            elif ctx.get(key) != expected:
                return Decision(False, f"condition_failed:{key}")
        return Decision(True, "allowed", list(rule.get("detokenize", [])))
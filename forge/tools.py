import json
import uuid
from pathlib import Path

from .audit import audit
from .phi import detokenize
from .sop_search import SOPSearch


class ToolExecutor:
    def __init__(self, policy, vault, cid, outbox="outbox", sop_directory="sops"):
        self.policy = policy
        self.vault = vault
        self.cid = cid
        self.outbox = Path(outbox)
        self.outbox.mkdir(parents=True, exist_ok=True)
        self.search = SOPSearch(sop_directory)

    def execute(self, name, arguments, agent_tools, context):
        decision = self.policy.check(name, context, agent_tools, cid=self.cid)
        audit(self.cid, "tool_call", tool=name, allowed=decision.allowed)
        if not decision.allowed:
            return {"tool": name, "allowed": False, "reason": decision.reason}

        if name == "search_sop":
            results = self.search.search(arguments.get("query", ""))
            audit(self.cid, "output", tool=name, sop_ids=[r["sop_id"] for r in results])
            return {"tool": name, "allowed": True, "results": results}

        payload = json.loads(json.dumps(arguments))
        payload = self._detokenize_payload(payload, decision.detokenize)

        if name == "route_to_work_queue":
            queue_key = payload.get("queue")
            payload["queue_label"] = self.policy.queue_label(queue_key)
            if payload["queue_label"] is None:
                audit(self.cid, "policy_decision", tool=name, allowed=False,
                      reason="unknown_work_queue")
                return {"tool": name, "allowed": False, "reason": "unknown_work_queue"}

        filename = f"{self.cid}-{name}-{uuid.uuid4().hex[:8]}.json"
        path = self.outbox / filename
        path.write_text(json.dumps({"correlation_id": self.cid, "action": name,
                                   "payload": payload}, indent=2), encoding="utf-8")
        audit(self.cid, "output", tool=name, file=str(path.as_posix()))
        return {"tool": name, "allowed": True, "file": str(path.as_posix()), "payload": payload}

    def _detokenize_payload(self, payload, allowed_fields):
        def replace(value):
            if not isinstance(value, str):
                return value
            return detokenize(value, self.cid, self.vault, set(allowed_fields))

        return {key: replace(value) for key, value in payload.items()}

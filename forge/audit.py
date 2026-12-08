"""Append-only JSONL logs. RULE: never put raw PHI in here -- only tokens, ids, names of tools."""
import json
import time
import uuid
from pathlib import Path

LOG_DIR = Path("logs")          # tests point this somewhere temporary


def new_correlation_id(doc_id):
    """One ID per letter. Every log line for that letter carries it."""
    return f"{doc_id}-{uuid.uuid4().hex[:8]}"


def _append(filename, record):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOG_DIR / filename, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def audit(cid, event, **data):
    """One line per step: what happened to which letter, and when."""
    _append("audit.jsonl", {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                            "correlation_id": cid, "event": event, **data})


def log_model_request(cid, step, model, messages, tools):
    """Exact payload sent to the model. evaluate.py scans this file for leaked PHI."""
    _append("model_requests.jsonl", {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                     "correlation_id": cid, "step": step, "model": model,
                                     "messages": messages, "tools": [t["function"]["name"] for t in tools]})
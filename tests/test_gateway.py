import json
from pathlib import Path
import pytest
import yaml
from forge import audit
from forge.gateway import Gateway, BudgetExceeded
from forge.phi import Vault, tokenize

ROOT = Path(__file__).resolve().parent.parent
LIMITS = yaml.safe_load((ROOT / "config" / "agents.yaml").read_text(encoding="utf-8"))["agents"]["denial_triage"]
LABELS = {l["document_id"]: l for l in json.loads((ROOT / "labels.json").read_text(encoding="utf-8"))["labels"]}
TOOLS = [{"type": "function", "function": {"name": "search_sop"}}]


@pytest.fixture(autouse=True)
def tmp_logs(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "LOG_DIR", tmp_path / "logs")
    return tmp_path / "logs"


def safe_letter(doc, tmp_path):
    text = (ROOT / "documents" / f"{doc}.txt").read_text(encoding="utf-8")
    return tokenize(text, doc, Vault(str(tmp_path / "v.db"))).safe_text


def test_mock_searches_then_decides(tmp_path):
    gw, msgs = Gateway(LIMITS, mock=True), [{"role": "user", "content": safe_letter("DOC-001", tmp_path)}]
    r1 = gw.call("c1", msgs, TOOLS)
    assert r1["tool_calls"][0]["name"] == "search_sop"
    msgs += [r1["message"], {"role": "tool", "tool_call_id": r1["tool_calls"][0]["id"], "content": "SOP-101"}]
    r2 = gw.call("c1", msgs, TOOLS)
    assert r2["tool_calls"][0]["name"] == "route_to_work_queue"
    assert r2["tool_calls"][0]["arguments"]["queue"] == "correct_and_resubmit"


def test_budget_max_steps(tmp_path):
    gw = Gateway({**LIMITS, "max_steps": 2}, mock=True)
    msgs = [{"role": "user", "content": "x"}]
    gw.call("c", msgs, TOOLS); gw.call("c", msgs, TOOLS)
    with pytest.raises(BudgetExceeded):
        gw.call("c", msgs, TOOLS)


def test_budget_cost(tmp_path):
    gw = Gateway({**LIMITS, "max_cost_usd_per_run": 0.0}, mock=True)
    with pytest.raises(BudgetExceeded):
        gw.call("c", [{"role": "user", "content": "x"}], TOOLS)


def test_real_mode_needs_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        Gateway(LIMITS, mock=False)


def test_logs_have_no_phi(tmp_path, tmp_logs):
    for doc in LABELS:
        gw = Gateway(LIMITS, mock=True)
        gw.call(doc, [{"role": "user", "content": safe_letter(doc, tmp_path)}], TOOLS)
    logs = "".join(p.read_text(encoding="utf-8") for p in tmp_logs.glob("*.jsonl")).lower()
    assert "model_call" in logs
    for l in LABELS.values():
        for value in l["phi"].values():
            assert value.lower() not in logs
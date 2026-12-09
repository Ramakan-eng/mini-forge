import pytest
from forge import audit
from forge.catalogue import load_agent, UnknownAgent
from forge.letter import parse_billed_amount
from forge.policy import Policy


@pytest.fixture(autouse=True)
def tmp_logs(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "LOG_DIR", tmp_path / "logs")


P = Policy()
AGENT_TOOLS = load_agent("denial_triage")["allowed_tools"]


def test_catalogue_loads_known_agent():
    assert load_agent("denial_triage")["max_steps"] == 8


def test_catalogue_refuses_unknown_agent():
    with pytest.raises(UnknownAgent):
        load_agent("free_style_agent")


@pytest.mark.parametrize("tool,fields", [
    ("search_sop", []),
    ("flag_for_human_review", ["claim_number"]),
    ("route_to_work_queue", ["claim_number", "date_of_service"]),
])
def test_allowed_tools_and_scoped_fields(tool, fields):
    d = P.check(tool, agent_tools=AGENT_TOOLS)
    assert d.allowed and d.detokenize == fields


@pytest.mark.parametrize("tool", ["submit_to_payer", "write_off", "delete_everything"])
def test_dangerous_or_unknown_tools_denied(tool):
    assert not P.check(tool, agent_tools=AGENT_TOOLS).allowed


def test_policy_denies_even_if_agent_allowlist_were_wrong():
    assert not P.check("submit_to_payer", agent_tools=None).allowed      # rule itself says deny
    assert not P.check("write_off", agent_tools=["write_off"]).allowed


@pytest.mark.parametrize("amount,ok", [(420, True), (5000, True), (5000.01, False), (12800, False), (None, False)])
def test_draft_appeal_amount_limit(amount, ok):
    ctx = {"category": "medical_necessity", "billed_amount": amount}
    assert P.check("draft_appeal", ctx, AGENT_TOOLS).allowed is ok


def test_draft_appeal_wrong_category_denied():
    assert not P.check("draft_appeal", {"category": "timely_filing", "billed_amount": 100}, AGENT_TOOLS).allowed


def test_draft_appeal_fields():
    d = P.check("draft_appeal", {"category": "medical_necessity", "billed_amount": 980}, AGENT_TOOLS)
    assert set(d.detokenize) == {"patient_name", "member_id", "claim_number", "date_of_service"}


def test_queue_labels():
    assert P.queue_label("verify_eligibility") == "Eligibility"
    assert P.queue_label("made_up_queue") is None


def test_denial_is_audited(tmp_path):
    P.check("submit_to_payer", agent_tools=AGENT_TOOLS, cid="c9")
    assert "policy_decision" in (tmp_path / "logs" / "audit.jsonl").read_text(encoding="utf-8")


def test_parse_billed_amount():
    assert parse_billed_amount("Billed amount: $12,800.00") == 12800.0
    assert parse_billed_amount("Billed amount: $980.00") == 980.0
    assert parse_billed_amount("no amount here") is None
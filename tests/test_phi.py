import json
from pathlib import Path
import pytest
from forge.phi import Vault, tokenize, detokenize

ROOT = Path(__file__).resolve().parent.parent
LABELS = {l["document_id"]: l
          for l in json.loads((ROOT / "labels.json").read_text(encoding="utf-8"))["labels"]}
DOCS = sorted((ROOT / "documents").glob("*.txt"))
HEADER = ("Patient: Jane Roe\nDate of birth: 1980-03-12\nMember ID: TEST-MBR-0099\n"
          "Claim number: TEST-CLM-9\nDate of service: 2026-09-01\n\n")


@pytest.fixture
def vault(tmp_path):
    return Vault(str(tmp_path / "test_vault.db"))


@pytest.mark.parametrize("path", DOCS, ids=lambda p: p.stem)
def test_no_phi_leaks(path, vault):
    r = tokenize(path.read_text(encoding="utf-8"), path.stem, vault)
    assert r.ok, r.reasons
    for value in LABELS[path.stem]["phi"].values():
        assert value.lower() not in r.safe_text.lower()


def test_scoped_detokenize(vault):
    tokenize(DOCS[0].read_text(encoding="utf-8"), "X", vault)
    out = detokenize("[CLAIM_NUMBER] [PATIENT_NAME]", "X", vault, {"claim_number"})
    assert "TEST-CLM" in out and "[PATIENT_NAME]" in out


def test_fail_closed_on_ssn(vault):
    assert not tokenize(HEADER + "SSN 123-45-6789", "Y", vault).ok


def test_fail_closed_on_unknown_format(vault):
    assert not tokenize("a letter with no header at all", "Z", vault).ok


def test_revoke(vault):
    tokenize(DOCS[0].read_text(encoding="utf-8"), "R", vault)
    assert vault.revoke("R") == 5
    assert vault.get("R", "[CLAIM_NUMBER]") is None
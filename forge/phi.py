"""PHI tokenization + vault.  Rule: the model only ever sees the SAFE text this file returns."""
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime

# 1) The labelled lines at the top of every letter -> these are the PHI fields we know about.
HEADER_FIELDS = {
    "patient_name":    r"^Patient:[ \t]*(.+)$",
    "date_of_birth":   r"^Date of birth:[ \t]*(.+)$",
    "member_id":       r"^Member ID:[ \t]*(.+)$",
    "claim_number":    r"^Claim number:[ \t]*(.+)$",
    "date_of_service": r"^Date of service:[ \t]*(.+)$",
}

# 2) Things that should NEVER survive tokenization. If one does -> fail closed.
SUSPICIOUS = {
    "id_pattern": r"\b[A-Z]{2,}-[A-Z]{2,}-\d+\b",                 # e.g. TEST-MBR-0001
    "ssn":        r"\b\d{3}-\d{2}-\d{4}\b",
    "phone":      r"\b\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}\b",
    "email":      r"[\w.+-]+@[\w-]+\.[\w.]+",
    "dob_in_text": r"(?:born|birth|dob)[^\d\n]{0,20}\d{1,4}[-/]\d{1,2}[-/]\d{1,4}",
    "unlabelled_name": r"^(?:patient|member|insured|subscriber)(?: name)?:[ \t]*(?!\[)\S+",
}
NAME_STOPWORDS = {"test", "patient", "mr", "mrs", "ms", "dr", "jr", "sr"}


class Vault:
    """token -> real value, kept in SQLite, separated per letter by correlation_id."""
    def __init__(self, path="vault.db"):
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS vault(
            correlation_id TEXT, token TEXT, field TEXT, value TEXT,
            PRIMARY KEY (correlation_id, token))""")

    def put(self, cid, token, field_name, value):
        self.db.execute("INSERT OR REPLACE INTO vault VALUES (?,?,?,?)", (cid, token, field_name, value))
        self.db.commit()

    def get(self, cid, token):
        row = self.db.execute("SELECT field, value FROM vault WHERE correlation_id=? AND token=?",
                              (cid, token)).fetchone()
        return row  # (field, value) or None

    def revoke(self, cid):            # consent revocation (bonus)
        n = self.db.execute("DELETE FROM vault WHERE correlation_id=?", (cid,)).rowcount
        self.db.commit()
        return n


@dataclass
class TokenizeResult:
    safe_text: str
    ok: bool                                   # False -> fail closed, do NOT call the model
    reasons: list = field(default_factory=list)
    fields_found: list = field(default_factory=list)


def _variants(field_name, value):
    """The same date can be written many ways inside a sentence. Cover the common ones."""
    out = {value}
    if field_name in ("date_of_birth", "date_of_service"):
        try:
            d = datetime.strptime(value, "%Y-%m-%d")
            out |= {d.strftime("%m/%d/%Y"), d.strftime("%d/%m/%Y"),
                    f"{d.strftime('%B')} {d.day}, {d.year}", f"{d.strftime('%b')} {d.day}, {d.year}"}
        except ValueError:
            pass
    return out


def tokenize(text, cid, vault):
    found = {}
    for fname, pattern in HEADER_FIELDS.items():
        m = re.search(pattern, text, re.M | re.I)
        if m and m.group(1).strip():
            found[fname] = m.group(1).strip()

    safe = text
    for fname, value in found.items():
        token = f"[{fname.upper()}]"
        vault.put(cid, token, fname, value)
        # replace the value EVERYWHERE (header AND inside sentences), longest variant first
        for v in sorted(_variants(fname, value), key=len, reverse=True):
            safe = re.sub(re.escape(v), token, safe, flags=re.I)

    reasons = []
    if not found:
        reasons.append("no_phi_fields_found")                       # unknown format -> don't trust it
    for label, pattern in SUSPICIOUS.items():
        if re.search(pattern, safe, re.I | re.M):
            reasons.append(f"residual:{label}")
    for part in found.get("patient_name", "").split():              # surname/first name alone
        if len(part) >= 3 and part.lower() not in NAME_STOPWORDS and re.search(rf"\b{re.escape(part)}\b", safe, re.I):
            reasons.append("residual:name_part")
    for fname, value in found.items():                              # final self-check
        if value.lower() in safe.lower():
            reasons.append(f"residual:{fname}")

    return TokenizeResult(safe, ok=not reasons, reasons=reasons, fields_found=list(found))


def detokenize(text, cid, vault, allowed_fields):
    """Put real values back ONLY for fields in allowed_fields. Others stay as tokens."""
    def repl(m):
        row = vault.get(cid, m.group(0))
        return row[1] if row and row[0] in allowed_fields else m.group(0)
    return re.sub(r"\[[A-Z_]+\]", repl, text)



if __name__ == "__main__":
    import sys
    from pathlib import Path
    path = Path(sys.argv[1])
    r = tokenize(path.read_text(encoding="utf-8"), path.stem, Vault("demo_vault.db"))
    print(r.safe_text)
    print("OK:", r.ok, "| reasons:", r.reasons)
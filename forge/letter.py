"""Facts we read from the letter with plain CODE (never from the model), because policy decisions rely on them."""
import re


def parse_billed_amount(text):
    """'Billed amount: $12,800.00' -> 12800.0.  None if it cannot be read (policy then fails closed)."""
    m = re.search(r"billed amount:\s*\$?\s*([\d,]+(?:\.\d+)?)", text, re.I)
    return float(m.group(1).replace(",", "")) if m else None
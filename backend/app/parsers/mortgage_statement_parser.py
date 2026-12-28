"""Mortgage statement PDF parser.

Unlike bank/card statements (`pdf_parser.py`), a mortgage statement is a
one-page summary of label: value pairs ("Principal Balance $350,245.67",
"Interest $1,205.44"), not a table of dated transactions. This parser scans
extracted text line-by-line, matching each target field against a small set
of label regexes and pulling the nearest dollar amount.

Field extraction has not yet been validated against a real statement from
every servicer — it is seeded with vocabulary that is near-universal across
US mortgage statements (Principal / Interest / Escrow / Unpaid Principal
Balance / Statement Date). Low-confidence or missing fields are surfaced via
`missing_fields` so the caller can prompt the user to correct them rather
than silently persisting a wrong number.
"""
import io
import re
from datetime import date as DateClass
from typing import Optional

import pdfplumber

_SERVICER_KEYWORDS: dict[str, list[str]] = {
    "Rocket Mortgage": ["rocket mortgage", "rocketmortgage.com", "quicken loans"],
    "Wells Fargo": ["wells fargo home mortgage", "wells fargo"],
    "Mr. Cooper": ["mr. cooper", "mr cooper", "mrcooper.com", "nationstar mortgage"],
    "Chase": ["chase.com", "jpmorgan chase"],
    "PennyMac": ["pennymac"],
    "loanDepot": ["loandepot"],
    "Freedom Mortgage": ["freedom mortgage"],
    "US Bank": ["u.s. bank home mortgage", "us bank home mortgage"],
    "Citizens Bank": ["citizens bank"],
    "Flagstar": ["flagstar"],
    "Select Portfolio Servicing": ["select portfolio servicing", "spservicing.com"],
    "Carrington Mortgage": ["carrington mortgage"],
    "BECU": ["becu.org", "becu"],
}

_AMOUNT_TOKEN_RE = re.compile(r"\$?\s*(\d[\d,]*\.\d{2})")
_DATE_TOKEN_RE = re.compile(
    r"\b(\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}|[A-Za-z]+\s+\d{1,2},?\s+\d{4})\b"
)

# \s* (not \s+) throughout: pdfplumber's text extraction frequently squishes
# adjacent words together with no space at all when a PDF has no explicit
# space character between them (e.g. "StatementDate:", "OutstandingPrincipal:"
# — seen in real-world statements), so label regexes must tolerate zero
# whitespace as well as normal spacing.
_STATEMENT_DATE_LABELS = [
    re.compile(r"statement\s*date"),
    re.compile(r"statement\s*closing\s*date"),
    re.compile(r"billing\s*date"),
]
_LOAN_BALANCE_LABELS = [
    re.compile(r"(unpaid|outstanding|current|new)\s*principal\s*balance"),
    re.compile(r"\bprincipal\s*balance\b"),
    # Some statements print "Outstanding Principal" with no "Balance" suffix.
    re.compile(r"(unpaid|outstanding|current|new)\s*principal\b"),
]
_PRINCIPAL_PAID_LABELS = [re.compile(r"\bprincipal\b")]
_PRINCIPAL_PAID_EXCLUDE = [re.compile(r"balance")]
_INTEREST_PAID_LABELS = [re.compile(r"\binterest\b")]
_INTEREST_PAID_EXCLUDE = [re.compile(r"rate"), re.compile(r"balance")]
_ESCROW_LABELS = [
    re.compile(r"escrow"),
    re.compile(r"taxes?\s*(and|&)\s*insurance"),
]
_ESCROW_EXCLUDE = [re.compile(r"balance")]
_PAYMENT_AMOUNT_LABELS = [
    re.compile(r"total\s*(amount\s*)?(due|payment)"),
    re.compile(r"regular\s*monthly\s*payment"),
    re.compile(r"payment\s*amount"),
    re.compile(r"\bamount\s*due\b"),
]
# Many statements print two breakdowns: what's due THIS cycle (under an
# "Explanation of Amount Due" style section) and what was actually paid since
# the last statement (under a "Paid Since Last Statement" / "Past Payments
# Breakdown" style section). Only the latter is a real cash outflow, so once
# one of these markers is seen, principal/interest/escrow PAID amounts are
# searched only from that point on — otherwise the (larger, upcoming) amount
# due gets mistaken for money already spent.
_PAID_SECTION_MARKERS = [
    re.compile(r"paid\s*since\s*last\s*statement"),
    re.compile(r"past\s*payments?\s*breakdown"),
    re.compile(r"payments?\s*this\s*period"),
]

_FIELD_NAMES = [
    "statement_date",
    "loan_balance",
    "principal_paid",
    "interest_paid",
    "escrow_paid",
    "payment_amount",
]
_REQUIRED_FIELDS = {"statement_date", "loan_balance", "interest_paid"}


def _first_amount(line: str) -> Optional[float]:
    m = _AMOUNT_TOKEN_RE.search(line)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def _parse_date_token(text: str) -> Optional[DateClass]:
    import pandas as pd

    m = _DATE_TOKEN_RE.search(text)
    if not m:
        return None
    try:
        return pd.to_datetime(m.group(1)).date()
    except Exception:
        return None


def _find_label_amount(
    lines: list[str],
    label_res: list[re.Pattern],
    exclude_res: list[re.Pattern] = (),
) -> Optional[float]:
    for idx, line in enumerate(lines):
        low = line.lower()
        if any(ex.search(low) for ex in exclude_res):
            continue
        match = next((m for lr in label_res if (m := lr.search(low))), None)
        if match is None:
            continue
        # Side-by-side columns in the original PDF (e.g. "Account Info" next
        # to "Explanation of Amount Due") often land on the same extracted
        # text line, so grabbing the first dollar amount anywhere on the line
        # can pick up a different field's value entirely. Search only the
        # text after the label match itself.
        amt = _first_amount(line[match.end():])
        if amt is not None:
            return amt
        # Table extraction sometimes splits a label from its value onto the
        # next line or column — peek ahead for a lone amount.
        for j in range(idx + 1, min(idx + 3, len(lines))):
            amt = _first_amount(lines[j])
            if amt is not None:
                return amt
    return None


def _find_label_date(lines: list[str], label_res: list[re.Pattern]) -> Optional[DateClass]:
    for idx, line in enumerate(lines):
        low = line.lower()
        if not any(lr.search(low) for lr in label_res):
            continue
        d = _parse_date_token(line)
        if d is not None:
            return d
        for j in range(idx + 1, min(idx + 3, len(lines))):
            d = _parse_date_token(lines[j])
            if d is not None:
                return d
    return None


def _detect_servicer(text: str) -> Optional[str]:
    lower = text.lower()
    for name, keywords in _SERVICER_KEYWORDS.items():
        if any(k in lower for k in keywords):
            return name
    return None


def parse_mortgage_statement(content: bytes) -> dict:
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        first_page_text = (pdf.pages[0].extract_text() or "") if pdf.pages else ""
        full_text = "\n".join(page.extract_text() or "" for page in pdf.pages)

    servicer = _detect_servicer(first_page_text)
    lines = [l for l in full_text.splitlines() if l.strip()]

    paid_section_start = next(
        (i for i, l in enumerate(lines) if any(m.search(l.lower()) for m in _PAID_SECTION_MARKERS)),
        None,
    )
    paid_lines = lines[paid_section_start:] if paid_section_start is not None else lines

    fields = {
        "statement_date": _find_label_date(lines, _STATEMENT_DATE_LABELS),
        "loan_balance": _find_label_amount(lines, _LOAN_BALANCE_LABELS),
        "principal_paid": _find_label_amount(
            paid_lines, _PRINCIPAL_PAID_LABELS, _PRINCIPAL_PAID_EXCLUDE
        ),
        "interest_paid": _find_label_amount(
            paid_lines, _INTEREST_PAID_LABELS, _INTEREST_PAID_EXCLUDE
        ),
        "escrow_paid": _find_label_amount(paid_lines, _ESCROW_LABELS, _ESCROW_EXCLUDE),
        "payment_amount": _find_label_amount(lines, _PAYMENT_AMOUNT_LABELS),
    }

    missing_fields = [name for name in _FIELD_NAMES if fields[name] is None]
    confidence = (len(_FIELD_NAMES) - len(missing_fields)) / len(_FIELD_NAMES)
    if any(name in missing_fields for name in _REQUIRED_FIELDS):
        confidence = min(confidence, 0.4)

    return {
        "servicer": servicer,
        "confidence": round(confidence, 2),
        "fields": fields,
        "missing_fields": missing_fields,
    }

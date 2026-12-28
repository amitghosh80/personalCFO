"""Unit tests for mortgage_statement_parser internals, targeting pure
label/value extraction functions against synthetic statement text — no real
PDF needed. Most fixtures are synthetic, styled after common US mortgage
statement vocabulary (Principal / Interest / Escrow / Unpaid Principal
Balance / Statement Date). The squished-text and merged-column tests below
are modeled on a real BECU statement used to validate this parser —
pdfplumber's text extraction squished adjacent words together with no space
("StatementDate:", "OutstandingPrincipal:") and merged two side-by-side PDF
columns onto one text line, both of which broke the original \\s+-based,
whole-line-first-amount extraction. Field values in these fixtures are
fabricated, not the real statement's numbers."""
from datetime import date

from app.parsers.mortgage_statement_parser import (
    _detect_servicer,
    _find_label_amount,
    _find_label_date,
    _LOAN_BALANCE_LABELS,
    _PRINCIPAL_PAID_LABELS,
    _PRINCIPAL_PAID_EXCLUDE,
    _INTEREST_PAID_LABELS,
    _INTEREST_PAID_EXCLUDE,
    _ESCROW_LABELS,
    _ESCROW_EXCLUDE,
    _PAYMENT_AMOUNT_LABELS,
    _STATEMENT_DATE_LABELS,
)


# ── Servicer detection ──────────────────────────────────────────────────

def test_detects_rocket_mortgage():
    text = "Rocket Mortgage LLC\n1050 Woodward Ave, Detroit, MI 48226\nrocketmortgage.com"
    assert _detect_servicer(text) == "Rocket Mortgage"


def test_detects_wells_fargo_home_mortgage():
    text = "Wells Fargo Home Mortgage\nP.O. Box 10335 Des Moines, IA 50306"
    assert _detect_servicer(text) == "Wells Fargo"


def test_unknown_servicer_returns_none():
    assert _detect_servicer("Acme Loan Servicing Co.") is None


def test_detects_becu():
    text = "Website:BECU.org\nCustomerService/PayByPhone:877-747-BECU"
    assert _detect_servicer(text) == "BECU"


# ── Squished text (no space between words) ──────────────────────────────

def test_squished_statement_date_label():
    lines = ["StatementDate: 11/16/26", "AccountNumber: 0187906839"]
    assert _find_label_date(lines, _STATEMENT_DATE_LABELS) == date(2026, 11, 16)


def test_squished_outstanding_principal_without_balance_suffix():
    # Real statements sometimes print "Outstanding Principal" with no
    # trailing "Balance" word at all.
    lines = ["OutstandingPrincipal: $1,351,156.39"]
    assert _find_label_amount(lines, _LOAN_BALANCE_LABELS) == 1351156.39


# ── Position-aware extraction on PDF-merged side-by-side columns ────────

def test_merged_column_line_extracts_value_after_each_labels_own_position():
    # Two side-by-side PDF columns ("Account Info" / "Amount Due") landing on
    # one extracted text line. Taking the first dollar amount on the whole
    # line (the old behavior) would wrongly give both fields the same value.
    lines = ["OutstandingPrincipal: $1,351,156.39 Principal $1,582.77"]
    assert _find_label_amount(lines, _LOAN_BALANCE_LABELS) == 1351156.39
    assert _find_label_amount(lines, _PRINCIPAL_PAID_LABELS, _PRINCIPAL_PAID_EXCLUDE) == 1582.77


# ── Statement date ──────────────────────────────────────────────────────

def test_finds_statement_date_same_line():
    lines = ["Account Number: 1234567890", "Statement Date: 11/01/2026", "Amount Due: $1,975.67"]
    assert _find_label_date(lines, _STATEMENT_DATE_LABELS) == date(2026, 11, 1)


def test_finds_statement_closing_date_written_out():
    lines = ["Statement Closing Date November 1, 2026"]
    assert _find_label_date(lines, _STATEMENT_DATE_LABELS) == date(2026, 11, 1)


# ── Loan / principal balance vs. principal paid ─────────────────────────

def test_loan_balance_distinct_from_principal_paid():
    lines = [
        "Unpaid Principal Balance $350,245.67",
        "Payment Breakdown",
        "Principal $450.23",
        "Interest $1,205.44",
    ]
    loan_balance = _find_label_amount(lines, _LOAN_BALANCE_LABELS)
    principal_paid = _find_label_amount(lines, _PRINCIPAL_PAID_LABELS, _PRINCIPAL_PAID_EXCLUDE)
    assert loan_balance == 350245.67
    assert principal_paid == 450.23


def test_principal_balance_line_excluded_from_principal_paid():
    lines = ["Current Principal Balance $350,245.67"]
    assert _find_label_amount(lines, _PRINCIPAL_PAID_LABELS, _PRINCIPAL_PAID_EXCLUDE) is None


# ── Interest paid vs. interest rate ─────────────────────────────────────

def test_interest_paid_distinct_from_interest_rate():
    lines = ["Interest Rate 6.125%", "Interest $1,205.44"]
    assert _find_label_amount(lines, _INTEREST_PAID_LABELS, _INTEREST_PAID_EXCLUDE) == 1205.44


# ── Escrow ───────────────────────────────────────────────────────────────

def test_escrow_taxes_and_insurance_label():
    lines = ["Escrow (Taxes and Insurance) $320.00"]
    assert _find_label_amount(lines, _ESCROW_LABELS, _ESCROW_EXCLUDE) == 320.00


def test_escrow_balance_line_excluded():
    lines = ["Escrow Balance $4,120.00", "Escrow $320.00"]
    assert _find_label_amount(lines, _ESCROW_LABELS, _ESCROW_EXCLUDE) == 320.00


# ── Payment amount ───────────────────────────────────────────────────────

def test_total_amount_due_label():
    lines = ["Total Amount Due $1,975.67"]
    assert _find_label_amount(lines, _PAYMENT_AMOUNT_LABELS) == 1975.67


def test_regular_monthly_payment_label():
    lines = ["Regular Monthly Payment $1,975.67"]
    assert _find_label_amount(lines, _PAYMENT_AMOUNT_LABELS) == 1975.67


# ── Label/value split across adjacent lines (table extraction artifact) ──

def test_label_and_amount_split_across_lines():
    lines = ["Unpaid Principal Balance", "$350,245.67"]
    assert _find_label_amount(lines, _LOAN_BALANCE_LABELS) == 350245.67


# ── Full pipeline field extraction + confidence/missing_fields ──────────

def test_parse_mortgage_statement_field_extraction_and_confidence(monkeypatch):
    import app.parsers.mortgage_statement_parser as mod

    text = (
        "Rocket Mortgage LLC\n"
        "Statement Date: 11/01/2026\n"
        "Unpaid Principal Balance $350,245.67\n"
        "Principal $450.23\n"
        "Interest $1,205.44\n"
        "Escrow (Taxes and Insurance) $320.00\n"
        "Total Amount Due $1,975.67\n"
    )

    class FakePage:
        def extract_text(self):
            return text

    class FakePDF:
        pages = [FakePage()]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(mod.pdfplumber, "open", lambda *_a, **_kw: FakePDF())

    result = mod.parse_mortgage_statement(b"irrelevant-bytes")
    assert result["servicer"] == "Rocket Mortgage"
    assert result["missing_fields"] == []
    assert result["confidence"] == 1.0
    assert result["fields"]["statement_date"] == date(2026, 11, 1)
    assert result["fields"]["loan_balance"] == 350245.67
    assert result["fields"]["principal_paid"] == 450.23
    assert result["fields"]["interest_paid"] == 1205.44
    assert result["fields"]["escrow_paid"] == 320.00
    assert result["fields"]["payment_amount"] == 1975.67


def test_parse_mortgage_statement_prefers_paid_section_over_amount_due(monkeypatch):
    """When a statement shows both what's due this cycle and what was
    actually paid since the last statement, principal/interest/escrow must
    come from the "paid" section — the "due" amounts aren't a cash outflow
    yet. Modeled on the real BECU statement structure."""
    import app.parsers.mortgage_statement_parser as mod

    text = (
        "BECU\n"
        "StatementDate: 11/16/26\n"
        "OutstandingPrincipal: $1,351,156.39 Principal $1,582.77\n"
        "EscrowBalance: $2,444.46 Interest $7,037.27\n"
        "Escrow(forTaxesand/orInsurance) $1,414.31\n"
        "TotalAmountDue: $10,034.35\n"
        "PastPaymentsBreakdown\n"
        "PaidSinceLastStatement PaidYeartoDate\n"
        "Principal $1,574.57 $16,878.44\n"
        "Interest $7,045.47 $77,942.00\n"
        "Escrow(Taxesand/orInsurance) $1,414.31 $13,902.43\n"
    )

    class FakePage:
        def extract_text(self):
            return text

    class FakePDF:
        pages = [FakePage()]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(mod.pdfplumber, "open", lambda *_a, **_kw: FakePDF())

    result = mod.parse_mortgage_statement(b"irrelevant-bytes")
    assert result["servicer"] == "BECU"
    assert result["fields"]["statement_date"] == date(2026, 11, 16)
    assert result["fields"]["loan_balance"] == 1351156.39
    # Paid-since-last-statement values, NOT the amount-due values above them.
    assert result["fields"]["principal_paid"] == 1574.57
    assert result["fields"]["interest_paid"] == 7045.47
    assert result["fields"]["escrow_paid"] == 1414.31
    assert result["fields"]["payment_amount"] == 10034.35


def test_parse_mortgage_statement_flags_missing_fields(monkeypatch):
    import app.parsers.mortgage_statement_parser as mod

    text = "Unknown Servicer Inc.\nStatement Date: 11/01/2026\nUnpaid Principal Balance $350,245.67\n"

    class FakePage:
        def extract_text(self):
            return text

    class FakePDF:
        pages = [FakePage()]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(mod.pdfplumber, "open", lambda *_a, **_kw: FakePDF())

    result = mod.parse_mortgage_statement(b"irrelevant-bytes")
    assert result["servicer"] is None
    assert "interest_paid" in result["missing_fields"]
    assert result["confidence"] < 1.0

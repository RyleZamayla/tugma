"""Parse BPI savings-account statement PDFs into transactions.

Uses pypdfium2 for text extraction. (pdfplumber only sees 2 of the 6
pages in these BPI files, so it is not used.)

Debit vs credit is decided from the running balance, not from column
position, and every statement is checked against its own summary page:
beginning balance + credits - debits must equal the ending balance, and
the parsed totals must equal the printed TOTAL DEBIT / TOTAL CREDIT.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pypdfium2 as pdfium

MONTHS = {m: i for i, m in enumerate(
    "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), start=1)}

AMT = r"-?[\d,]+\.\d{2}"
ROW_RE = re.compile(
    rf"^(?P<mon>[A-Z][a-z]{{2}}) (?P<day>\d{{2}}) (?P<body>.*?) (?P<amt>{AMT}) (?P<bal>{AMT})$")
PERIOD_RE = re.compile(
    r"PERIOD (?:COVERED )?(?:FOR THE PERIOD )?([A-Z]{3}) (\d{2}), (\d{4}) - ([A-Z]{3}) (\d{2}), (\d{4})")


def money(s: str) -> Decimal:
    return Decimal(s.replace(",", ""))


@dataclass
class BankTxn:
    id: str
    date: date
    description: str
    details: str
    debit: Decimal
    credit: Decimal
    balance: Decimal
    statement: str
    kind: str = ""          # see classify()
    counterparty: str = ""  # name from FROM:/TO: lines
    page: int = 0           # page of the PDF the line is on (1-based)
    raw: str = ""           # the line exactly as printed on the statement

    @property
    def amount(self) -> Decimal:
        return self.credit if self.credit else self.debit

    @property
    def direction(self) -> str:
        return "in" if self.credit else "out"


@dataclass
class Statement:
    file: str
    account: str
    period_start: date
    period_end: date
    beginning: Decimal
    ending: Decimal
    total_credit: Decimal
    total_debit: Decimal
    txns: list[BankTxn] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.period_start:%b %d} – {self.period_end:%b %d, %Y}"


def classify(desc: str, details: str) -> tuple[str, str]:
    d = desc.upper()
    m = re.search(r"FROM:\s*(.+)", details)
    if m:
        return "fund_in", m.group(1).strip()
    m = re.search(r"TO:\s*([^,]+)", details)
    if m and "PREPAID" not in details.upper():
        return "fund_out", m.group(1).strip()
    if "INSTAPAY TRANSFER FEE" in d:
        return "fee", ""
    if "INSTAPAY" in d or "PESONET" in d:
        return "transfer_out", ""
    if "ELINK" in d and "REMITTANCE" in details.upper():
        return "remittance_in", ""
    if "ELINK" in d:
        return "interbank_in", ""
    if "ATM" in d:
        return "atm_deposit", ""
    if "BIZLINK" in d:
        return "payroll_in", ""
    if "INTEREST" in d:
        return "interest", ""
    if "TAX" in d:
        return "tax", ""
    if "MERCHANT" in d:
        return "merchant", ""
    if "PHONE" in d:
        return "phone_reload", ""
    return "other", ""


def _split_desc(body: str) -> tuple[str, str]:
    """Split '<description> <ref> <details>' on the 3-digit ref code if present."""
    m = re.match(r"^((?:\d{4} )?[A-Za-z][^\d]*?) (\d{3,4})(?: (.*))?$", body)
    if m:
        return m.group(1), f"{m.group(2)} {m.group(3) or ''}".strip()
    for key in ("TRANSFER TO OTHER BANK", "PAYMENT TO MERCHANT", "BIZLINK"):
        if key in body:
            i = body.index(key)
            if i > 0:
                return body[:i].strip(), body[i:]
    return body, ""


def parse_statement(path: str | Path) -> Statement:
    path = Path(path)
    doc = pdfium.PdfDocument(str(path))
    pages = [doc[i].get_textpage().get_text_range() for i in range(len(doc))]
    doc.close()
    text = "\n".join(pages)
    lines = [(pno, ln.strip()) for pno, pg in enumerate(pages, start=1)
             for ln in pg.replace("\r", "").split("\n") if ln.strip()]

    pm = PERIOD_RE.search(text)
    if not pm:
        raise ValueError(f"{path.name}: not a BPI statement (no period found)")
    ps = date(int(pm.group(3)), MONTHS[pm.group(1)], int(pm.group(2)))
    pe = date(int(pm.group(6)), MONTHS[pm.group(4)], int(pm.group(5)))

    def grab(label: str) -> Decimal:
        m = re.search(rf"{label}\s+({AMT})", text)
        return money(m.group(1)) if m else Decimal("0")

    acct = re.search(r"(\d{4}-\d{4}-\d{2})", text)
    st = Statement(
        file=path.name, account=acct.group(1) if acct else "",
        period_start=ps, period_end=pe,
        beginning=grab("Beginning Balance"), ending=grab("Ending Balance"),
        total_credit=grab("Plus: Total Credits"), total_debit=grab("Less: Total Debits"),
    )

    prev = None
    for pno, ln in lines:
        if ln.startswith("BEGINNING BALANCE"):
            prev = money(ln.split()[-1])
            continue
        m = ROW_RE.match(ln)
        if not m or prev is None:
            continue
        mon = MONTHS[m.group("mon").upper()]
        year = ps.year if mon >= ps.month else pe.year
        d = date(year, mon, int(m.group("day")))
        amt, bal = money(m.group("amt")), money(m.group("bal"))
        delta = bal - prev
        if delta == amt:
            debit, credit = Decimal("0"), amt
        elif delta == -amt:
            debit, credit = amt, Decimal("0")
        else:
            st.problems.append(f"Balance jump on {d}: '{ln}' (prev {prev})")
            debit, credit = (Decimal("0"), amt) if delta > 0 else (amt, Decimal("0"))
        desc, details = _split_desc(m.group("body"))
        kind, cp = classify(desc, details or m.group("body"))
        seq = len(st.txns) + 1
        tid = f"B{ps:%y%m%d}-{seq:03d}"
        st.txns.append(BankTxn(tid, d, desc, details, debit, credit, bal, path.name, kind, cp, pno, ln))
        prev = bal

    pc = sum((t.credit for t in st.txns), Decimal("0"))
    pd = sum((t.debit for t in st.txns), Decimal("0"))
    if st.total_credit and pc != st.total_credit:
        st.problems.append(f"Parsed credits {pc:,} ≠ printed {st.total_credit:,}")
    if st.total_debit and pd != st.total_debit:
        st.problems.append(f"Parsed debits {pd:,} ≠ printed {st.total_debit:,}")
    if st.beginning + pc - pd != st.ending:
        st.problems.append("Beginning + credits − debits ≠ ending balance")
    return st


def file_fingerprint(path: str | Path) -> str:
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:12]


def load_statements(paths) -> list[Statement]:
    seen, out = set(), []
    for p in paths:
        st = parse_statement(p)
        key = (st.account, st.period_start, st.period_end)
        if key in seen:      # same statement dropped in twice
            continue
        seen.add(key)
        out.append(st)
    out.sort(key=lambda s: s.period_start)
    # continuity check between consecutive statements
    for a, b in zip(out, out[1:]):
        if a.ending != b.beginning:
            b.problems.append(
                f"Opening {b.beginning:,} ≠ previous closing {a.ending:,} ({a.label})")
    return out


if __name__ == "__main__":
    import sys
    for s in load_statements(sys.argv[1:]):
        print(s.file, s.label, len(s.txns), "txns", s.problems or "OK")

"""Agent A. Copies the lines off a PDF invoice. Code then checks every number."""

import asyncio
import io
import re
from decimal import Decimal

from agno.agent import Agent
from agno.media import File
from pydantic import BaseModel
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.agents.base import Reply, ask, load_prompt, make_model
from app.core.parse import BadFile, Problem, check_invoice, to_number
from app.models import Invoice, InvoiceLine

MAX_PAGES = 20
_NOT_DOLLARS = re.compile(
    r"[€£₹¥]|\b(EUR|GBP|INR|CAD|AUD|SGD|Rs\.?)\s?\d|\d\s?(EUR|GBP|INR|CAD|AUD|SGD)\b"
)


class ReadLine(BaseModel):
    description: str
    hours: str | None
    rate: str | None
    amount: str
    source_text: str


class ReadInvoice(BaseModel):
    number: str
    client: str
    lines: list[ReadLine]
    total: str
    total_source_text: str


def _number(text: str | None) -> Decimal | None:
    """ "40 hrs" and "$80.00/h" are fine. "8.000,00" is not clear enough, so it is None."""
    found = re.search(r"-?\s*\$?\s*-?\d[\d.,]*", text or "")
    return to_number(found[0].rstrip(".,")) if found else None


def _numbers_in(text: str) -> set[Decimal]:
    return {Decimal(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def _squash(text: str) -> str:
    return "".join(text.split())


def _as_printed(quote: str, pdf_text: str) -> str | None:
    """The same words as the PDF has them, spaces included, or None if they aren't there.

    The agent may write "Task 1 2 $50" as "Task 12 $50". Numbers are read from the PDF's text.
    """
    letters = [(place, letter) for place, letter in enumerate(pdf_text) if not letter.isspace()]
    start = "".join(letter for _, letter in letters).find(_squash(quote))
    if start < 0 or not _squash(quote):
        return None
    return pdf_text[letters[start][0] : letters[start + len(_squash(quote)) - 1][0] + 1]


def to_invoice(read: ReadInvoice, pdf_text: str) -> tuple[Invoice, list[Problem]]:
    """Every number must be in the line it came from, and that line must be in the PDF."""
    lines, problems = [], []
    for n, row in enumerate(read.lines, start=1):
        amount = _number(row.amount)
        line = InvoiceLine(
            id=f"L{n}",
            description=row.description,
            hours=_number(row.hours),
            rate=_number(row.rate),
            amount=(amount or Decimal(0)).quantize(Decimal("0.01")),
            source_text=row.source_text,
        )
        lines.append(line)
        printed = _numbers_in(_as_printed(row.source_text, pdf_text) or "")
        given = [value for value in (line.hours, line.rate, amount) if value is not None]
        found = all(abs(value) in printed for value in given)
        if amount is None or not found:
            text = f'We couldn\'t match "{row.description}" to the text of the PDF.'
            problems.append(Problem(line.id, text))

    amounts = [read.total_source_text, *(row.source_text for row in read.lines)]
    if any(map(_NOT_DOLLARS.search, amounts)):
        text = "This invoice doesn't look like it is in US dollars. Upload the dollar amounts."
        problems.append(Problem(None, text))
    total = _number(read.total)
    if total is None or _as_printed(read.total_source_text, pdf_text) is None:
        problems.append(Problem(None, "We couldn't find the invoice total in the PDF."))
        total = sum((line.amount for line in lines), Decimal(0))
    invoice = Invoice(number=read.number, client=read.client, lines=lines, total=total)
    return invoice, problems + check_invoice(invoice)


def pdf_text(pdf: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(pdf))
        if reader.is_encrypted:  # the AI provider refuses these too
            raise BadFile("This PDF is locked. Print it to a new PDF, or upload a CSV.")
        pages = reader.pages
        if len(pages) > MAX_PAGES:
            raise BadFile(f"The PDF has more than {MAX_PAGES} pages.")
        text = "\n".join(page.extract_text() for page in pages)
    except PyPdfError:
        raise BadFile("We couldn't open this PDF.") from None
    if not text.strip():
        raise BadFile("This PDF has no text, only pictures. Upload the invoice as a CSV.")
    return text


class InvoiceReader:
    name = "reader"

    def __init__(self) -> None:
        model = make_model("MODEL_READER", "claude-sonnet-5-6", effort="low")
        self.model = model.id
        self._agent = Agent(
            id="reader",
            name="reader",
            model=model,
            instructions=load_prompt("reader"),
            output_schema=ReadInvoice,
            telemetry=False,
        )

    async def read(self, pdf: bytes) -> tuple[Invoice, list[Problem], Reply]:
        text = await asyncio.to_thread(pdf_text, pdf)
        document = File(content=pdf, mime_type="application/pdf", filename="invoice.pdf")
        reply = await ask(self._agent, "Copy out this invoice.", ReadInvoice, files=[document])
        if not reply.content.lines:
            raise BadFile("We couldn't find any invoice lines in this PDF.")
        invoice, problems = to_invoice(reply.content, text)
        return invoice, problems, reply

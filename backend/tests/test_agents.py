"""The agents, with Anthropic's side of the network replaced by canned replies."""

import json
from decimal import Decimal as D
from io import BytesIO

import httpx2
import pytest
from pypdf import PdfWriter

from app.agents.base import AgentFailed, cost_of
from app.agents.checker import make_checker
from app.agents.classifier import make_classifier
from app.agents.reader import ReadInvoice, pdf_text, to_invoice
from app.core.parse import BadFile
from tests.factories import item, verdict


class FakeAnthropic:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, int):
            error = {"type": "error", "error": {"type": "x", "message": "nope"}}
            return httpx2.Response(reply, json=error, headers={"retry-after-ms": "1"})
        text, stop = reply if isinstance(reply, tuple) else (reply, "end_turn")
        return httpx2.Response(
            200,
            json={
                "id": "m", "type": "message", "role": "assistant", "model": "claude-sonnet-5-6",
                "content": [{"type": "text", "text": text}] if text else [],
                "stop_reason": stop, "stop_sequence": None,
                "usage": {"input_tokens": 1000, "output_tokens": 100,
                          "cache_read_input_tokens": 2000, "cache_creation_input_tokens": 400},
            },
        )  # fmt: skip


GOOD = verdict().model_dump_json()


@pytest.fixture
def anthropic(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-fake")

    def use(*replies) -> FakeAnthropic:
        fake = FakeAnthropic(*replies)
        monkeypatch.setattr("app.agents.base.TRANSPORT", httpx2.MockTransport(fake))
        return fake

    return use


async def test_a_good_reply(anthropic):
    fake = anthropic(GOOD)
    reply = await make_classifier("ghp_fake").check(item())
    assert reply.content == verdict()
    assert reply.tokens == {"input": 1000, "output": 100, "cache_read": 2000, "cache_write": 400}
    assert reply.first_input == 3400  # cached tokens were still read, so they count
    assert len(fake.requests) == 1


async def test_the_request_only_offers_the_two_read_tools(anthropic):
    fake = anthropic(GOOD)
    await make_classifier("ghp_fake").check(item())
    body = fake.requests[0]
    assert sorted(t["name"] for t in body["tools"]) == ["get_issue", "get_pull_request_changes"]
    assert body["model"] == "claude-sonnet-5-6"
    assert "temperature" not in body and "thinking" not in body  # both are refused by this model
    assert "R3" in str(body["system"]) and "Fix cart total" not in str(body["system"])


async def test_without_a_token_there_are_no_tools(anthropic):
    fake = anthropic(GOOD)
    await make_classifier("").check(item())
    assert not fake.requests[0].get("tools")


async def test_the_checker_is_blind_and_different(anthropic):
    fake = anthropic(GOOD)
    classifier, checker = make_classifier("ghp_fake"), make_checker("ghp_fake")
    await classifier.check(item())
    await checker.check(item())
    first, second = fake.requests
    assert first["model"] != second["model"]
    assert first["system"] != second["system"]
    assert first["messages"] == second["messages"]  # same input, with no hint of the first answer
    assert classifier.version != checker.version


@pytest.mark.parametrize("status", [429, 500, 529])
async def test_passing_trouble_is_retried(anthropic, status):
    fake = anthropic(status, status, GOOD)
    assert (await make_classifier("ghp_fake").check(item())).content == verdict()
    assert len(fake.requests) == 3


async def test_retries_stop_after_two(anthropic):
    fake = anthropic(529)
    with pytest.raises(AgentFailed) as error:
        await make_classifier("ghp_fake").check(item())
    assert (error.value.kind, len(fake.requests)) == ("provider", 3)


@pytest.mark.parametrize("status, kind", [(401, "bad_key"), (403, "bad_key"), (400, "bad_request")])
async def test_a_bad_key_or_request_is_never_retried(anthropic, status, kind):
    fake = anthropic(status)
    with pytest.raises(AgentFailed) as error:
        await make_classifier("ghp_fake").check(item())
    assert (error.value.kind, len(fake.requests)) == (kind, 1)


@pytest.mark.parametrize(
    "bad", ["Sorry, I can't.", ('{"item_id": "PR', "schema_enforcement_failed")]
)
async def test_broken_output_gets_one_more_try(anthropic, bad):
    fake = anthropic(bad, GOOD)
    assert (await make_classifier("ghp_fake").check(item())).content == verdict()
    assert len(fake.requests) == 2
    fake = anthropic(bad)
    with pytest.raises(AgentFailed) as error:
        await make_classifier("ghp_fake").check(item())
    assert (error.value.kind, len(fake.requests)) == ("bad_output", 2)


async def test_tokens_from_a_wasted_try_are_still_counted(anthropic):
    anthropic("not json", GOOD)
    reply = await make_classifier("ghp_fake").check(item())
    assert reply.tokens["input"] == 2000
    assert reply.first_input == 3400


async def test_a_refusal_is_a_failure(anthropic):
    anthropic(("", "refusal"))
    with pytest.raises(AgentFailed):
        await make_classifier("ghp_fake").check(item())


async def test_a_made_up_quote_gets_the_verdict_rejected(anthropic):
    made_up = verdict(evidence=[{"source": "body", "quote": "Nobody ever wrote this"}])
    anthropic(made_up.model_dump_json())
    with pytest.raises(AgentFailed) as error:
        await make_classifier("ghp_fake").check(item())
    assert error.value.kind == "bad_quote"


def test_cost_uses_every_kind_of_token():
    tokens = {"input": 1_000_000, "output": 1_000_000, "cache_read": 0, "cache_write": 0}
    assert cost_of("claude-sonnet-5-6", tokens) == D("12.00")
    cached = {"input": 0, "output": 0, "cache_read": 1_000_000, "cache_write": 1_000_000}
    assert cost_of("claude-opus-5-6", cached) == D("5.20")
    assert cost_of("someone-elses-model", tokens) is None  # unknown, so never shown as zero


PDF_TEXT = "Invoice 12\nDevelopment 100 h x $80.00  $8,000.00\nTotal $8,000.00"


def read(**line) -> ReadInvoice:
    base = {
        "description": "Development", "hours": "100", "rate": "80.00", "amount": "8,000.00",
        "source_text": "Development 100 h x $80.00 $8,000.00",
    }  # fmt: skip
    return ReadInvoice(
        number="12", client="Acme", total="8000.00", total_source_text="Total $8,000.00",
        lines=[base | line],
    )  # fmt: skip


def test_a_pdf_invoice_is_checked_against_its_own_text():
    invoice, problems = to_invoice(read(), PDF_TEXT)
    assert invoice.lines[0].amount == D("8000.00")
    assert problems == []


@pytest.mark.parametrize(
    "line",
    [
        {"amount": "9,000.00"},  # not in the source text
        {"hours": "90"},
        {"source_text": "Development 100 h x $80.00 $8,000.00 extra"},  # not in the PDF
    ],
)
def test_numbers_that_are_not_in_the_pdf_become_problems(line):
    _, problems = to_invoice(read(**line), PDF_TEXT)
    assert [p.line_id for p in problems][0] == "L1"


def test_numbers_come_from_the_pdf_even_if_the_agent_lost_a_space():
    page = "Task 1 2 $50.00 $100.00\nTotal $100.00"
    line = {"description": "Task 1", "hours": "2", "rate": "$50.00", "amount": "$100.00"}
    glued = read(**line, source_text="Task 12 $50.00 $100.00").model_copy(
        update={"total": "$100.00", "total_source_text": "Total $100.00"}
    )
    invoice, problems = to_invoice(glued, page)
    assert (problems, invoice.total) == ([], D("100.00"))


def test_other_currencies_are_pointed_out():
    page = "Entwicklung 10 80,00 EUR 800,00 EUR"
    line = {"description": "Entwicklung", "hours": "10", "rate": "80,00 EUR"}
    _, problems = to_invoice(read(**line, amount="800,00 EUR", source_text=page), page)
    assert any("US dollars" in problem.text for problem in problems)


def test_a_locked_pdf_says_what_to_do():
    writer, file = PdfWriter(), BytesIO()
    writer.add_blank_page(100, 100)
    writer.encrypt("secret", algorithm="RC4-128")
    writer.write(file)
    with pytest.raises(BadFile, match="locked"):
        pdf_text(file.getvalue())


async def test_the_writer_gets_one_retry_and_then_a_template(anthropic):
    from app.agents.writer import SummaryWriter, write_summary
    from tests.test_summary import FACTS

    seen = []
    good = "New software came to $5,120.00. Not tax advice. Confirm with a US CPA."
    fake = anthropic("Maintenance was 28%.", good)
    summary = await write_summary(SummaryWriter(), FACTS, lambda r, e: seen.append(e))
    assert (summary.text, summary.by) == (good, "agent")
    assert [error.kind if error else None for error in seen] == ["bad_number", None]
    assert "28" in str(fake.requests[1]["messages"])

    anthropic("Maintenance was 28%.")
    summary = await write_summary(SummaryWriter(), FACTS, lambda r, e: None)
    assert summary.by == "template"


async def test_an_answer_must_point_at_the_case_and_use_its_numbers():
    from app.agents.answer import CaseAnswer, is_grounded

    facts = {"lines": [{"id": "L1", "amount": "8000.00"}], "items": [{"id": "PR-41"}]}

    def answer(text, *pointers):
        points = [{"kind": kind, "id": id} for kind, id in pointers]
        return CaseAnswer(can_answer=True, answer=text, points_to=points)

    assert is_grounded(answer("The line is $8,000.", ("line", "L1")), facts)
    assert not is_grounded(answer("The line is $8,000."), facts)
    assert not is_grounded(answer("The line is $9,000.", ("line", "L1")), facts)
    assert not is_grounded(answer("See this.", ("item", "PR-999")), facts)

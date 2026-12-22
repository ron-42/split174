from decimal import Decimal as D

import pytest

from app.core.parse import (
    BadFile,
    check_invoice,
    parse_invoice_csv,
    parse_timelog_csv,
    to_number,
)


def test_an_invoice_csv():
    invoice = parse_invoice_csv(
        'description,hours,rate,amount\nDevelopment,100,$80.00,"$8,000.00"\nHosting,,,50\n'
    )
    assert [(x.id, x.hours, x.rate, x.amount) for x in invoice.lines] == [
        ("L1", D("100"), D("80.00"), D("8000.00")),
        ("L2", None, None, D("50")),
    ]
    assert invoice.total == D("8050.00")


def test_a_time_log_csv():
    entries = parse_timelog_csv(
        "Date,Hours,Description,Refs,Worked in US,Line\n"
        "2026-01-05,6.5,Export button,#12; #13,,1\n2026-01-06,2,Client call,,yes,\n"
    )
    assert [(e.id, e.hours, e.refs, e.worked_in_us, e.line_id) for e in entries] == [
        ("T1", D("6.5"), ["#12", "#13"], False, "L1"),
        ("T2", D("2"), [], True, None),
    ]


@pytest.mark.parametrize(
    "text, says",
    [
        ("", "empty"),
        ("date,description\n2026-01-05,x\n", "hours"),
        ("date,hours,description\n05/01/2026,1,x\n", "row 2"),
        ("date,hours,description\n2026-01-05,lots,x\n", "row 2"),
        ("date,hours,description\n2026-01-05,-1,x\n", "row 2"),
        ("date,hours,description\n2026-01-05,NaN,x\n", "row 2"),
        ("date,hours,description,worked in us\n2026-01-05,1,x,maybe\n", "row 2"),
    ],
)
def test_a_bad_time_log_says_where_the_problem_is(text, says):
    with pytest.raises(BadFile, match=says):
        parse_timelog_csv(text)


def test_arithmetic_mistakes_are_found():
    good = parse_invoice_csv("description,hours,rate,amount\nDev,100,80,8000\n")
    assert check_invoice(good) == []
    wrong_line = parse_invoice_csv("description,hours,rate,amount\nDev,100,80,8100\n")
    assert [p.line_id for p in check_invoice(wrong_line)] == ["L1"]
    wrong_total = good.model_copy(update={"total": D("9000")})
    assert [p.line_id for p in check_invoice(wrong_total)] == [None]


@pytest.mark.parametrize(
    "text, value",
    [("8,000.00", "8000.00"), ("1,00,000.00", "100000.00"), ("$ 80", "80"), ("-400", "-400"),
     (".5", "0.5"), ("USD 1,250", "1250")],
)  # fmt: skip
def test_numbers_people_really_write(text, value):
    assert to_number(text) == D(value)


@pytest.mark.parametrize(
    "text",
    ["8000,00", "1,5", "8.000,00", "1e5", "1E+30", "9" * 40, "1_000", "1,2,3", "", "-"],
)
def test_an_unclear_number_is_refused_not_guessed(text):
    assert to_number(text) is None


def test_a_broken_csv_is_explained():
    with pytest.raises(BadFile, match="couldn't read"):
        parse_invoice_csv('description,amount\n"' + "x" * 200_000 + '",1')


@pytest.mark.parametrize(
    "text, says",
    [
        ("description,hours,rate,amount\nHosting,,,1,200.00", "quotes"),  # was read as 1 dollar
        ("description;hours;rate;amount\nDev;1;1;1", "commas"),
        ("description\tamount\nDev\t1", "commas"),
        ("description,amount,amount\nDev,1,2", "same name"),
    ],
)
def test_a_badly_separated_file_is_refused(text, says):
    with pytest.raises(BadFile, match=says):
        parse_invoice_csv(text)


def test_empty_cells_at_the_end_of_a_row_are_fine():
    assert parse_invoice_csv("description,amount\nDev,5,,").total == D("5")


@pytest.mark.parametrize("name", ["Total", "TOTAL:", "Subtotal", "Grand total", "Amount due"])
def test_a_total_row_is_never_billed_as_work(name):
    with pytest.raises(BadFile, match="Row 3 is a total"):
        parse_invoice_csv(f"description,amount\nDev,800\n{name},800")


def test_total_can_still_be_part_of_a_description():
    assert parse_invoice_csv("description,amount\nTotal rewrite of search,800").total == D("800")


def test_every_row_says_what_it_was_for():
    with pytest.raises(BadFile, match="Row 2 has no description"):
        parse_timelog_csv("date,hours,description\n2026-11-02,5,")

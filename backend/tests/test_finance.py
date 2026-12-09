from datetime import date
from decimal import Decimal

import pytest

from app.finance import MoneyError, add_months, allocate, brl, due_dates, parse_br_money, plan_contract, to_money

D = Decimal


def test_to_money_rejects_float_and_extra_decimals():
    with pytest.raises(MoneyError):
        to_money(10.5)
    with pytest.raises(MoneyError):
        to_money("10.555")
    assert to_money("1500") == D("1500.00")


@pytest.mark.parametrize("raw,expected", [
    ("R$ 1.234,56", D("1234.56")), ("1234,5", D("1234.50")), ("1,234.56", D("1234.56")),
    ("1.500", D("1500.00")), (1500, D("1500.00")), (0.1 + 0.2, D("0.30")), ("abc", None), (None, None), ("-", None),
    ("R$ -50,00", D("-50.00")),
])
def test_parse_br_money(raw, expected):
    assert parse_br_money(raw) == expected


def test_month_end_dates():
    assert add_months(date(2026, 1, 31), 1, anchor_day=31) == date(2026, 2, 28)
    assert due_dates(date(2026, 1, 31), 3, "monthly") == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)]


def test_plan_without_interest_sums_exactly():
    p = plan_contract(D("1000.00"), D("0"), 3, "monthly", date(2026, 1, 1), date(2026, 2, 1), D("1.00"))
    amounts = [a for _, _, a in p.installments]
    assert amounts == [D("333.33"), D("333.33"), D("333.34")]
    assert sum(amounts) == p.total_due == D("1000.00")
    assert not p.over_legal_cap


def test_plan_simple_interest_and_cap():
    # 1% a.m. simples por ~3 meses (90 dias) sobre 1000 = 30,00
    p = plan_contract(D("1000.00"), D("1.00"), 3, "monthly", date(2026, 1, 1), date(2026, 2, 1), D("1.00"))
    assert p.months == D("3.0000") and p.interest_total == D("30.00") and p.total_due == D("1030.00")
    assert sum(a for _, _, a in p.installments) == p.total_due
    over = plan_contract(D("1000.00"), D("10"), 3, "monthly", date(2026, 1, 1), date(2026, 1, 31), D("1.00"))
    assert over.over_legal_cap


def test_many_installments_cent_precision():
    p = plan_contract(D("999.99"), D("0"), 7, "weekly", date(2026, 1, 1), date(2026, 1, 8), D("1"))
    assert sum(a for _, _, a in p.installments) == D("999.99")


def test_allocate_oldest_first_and_rejects_overpayment():
    plan = allocate(D("150.00"), [("a", D("100.00")), ("b", D("100.00"))])
    assert plan == [("a", D("100.00")), ("b", D("50.00"))]
    with pytest.raises(ValueError):
        allocate(D("201.00"), [("a", D("100.00")), ("b", D("100.00"))])
    with pytest.raises(ValueError):
        allocate(D("0"), [("a", D("1"))])


def test_brl():
    assert brl(D("1234567.8")) == "R$ 1.234.567,80"

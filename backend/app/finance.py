"""Regras financeiras puras (sem banco), testadas em tests/test_finance.py.

- Somente Decimal, arredondamento ROUND_HALF_EVEN só na casa dos centavos.
- Juros apenas SIMPLES sobre o principal (sem capitalização), e só quando documentados no contrato.
- Nenhuma multa/encargo automático.
"""
import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, Decimal, InvalidOperation

CENT = Decimal("0.01")
FREQUENCIES = {"weekly": "Semanal", "biweekly": "Quinzenal", "monthly": "Mensal"}


class MoneyError(ValueError):
    pass


def q(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_EVEN)


def to_money(value) -> Decimal:
    """Converte entrada da API (str/int/Decimal) em Decimal com 2 casas. Recusa float."""
    if isinstance(value, float):
        raise MoneyError("valores monetários devem ser enviados como texto, ex.: \"1500.00\"")
    try:
        d = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError) as e:
        raise MoneyError(f"valor inválido: {value!r}") from e
    if not d.is_finite():
        raise MoneyError("valor inválido")
    if d != d.quantize(CENT):
        raise MoneyError("use no máximo 2 casas decimais")
    return q(d)


_BR_NUM = re.compile(r"[^\d,.\-]")


def parse_br_money(raw) -> Decimal | None:
    """Interpreta valores vindos de planilhas/documentos: "R$ 1.234,56", "1234.56", 1234.5 (célula numérica).
    Retorna None se não houver número confiável (nunca inventa)."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, Decimal)):
        return q(Decimal(raw))
    if isinstance(raw, float):  # célula numérica de planilha
        return q(Decimal(repr(raw)))
    s = _BR_NUM.sub("", str(raw)).strip()
    if not s or s in {"-", ",", "."}:
        return None
    neg = s.startswith("-")
    s = s.replace("-", "")
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):  # 1.234,56
            s = s.replace(".", "").replace(",", ".")
        else:  # 1,234.56
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        s = s.replace(",", ".") if len(parts) == 2 and len(parts[1]) <= 2 else s.replace(",", "")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    elif "." in s and len(s.split(".")[1]) == 3:  # "1.500" = mil e quinhentos no padrão BR
        s = s.replace(".", "")
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    return q(-d if neg else d)


def add_months(d: date, months: int, anchor_day: int | None = None) -> date:
    day = anchor_day or d.day
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    return date(y, m, min(day, calendar.monthrange(y, m)[1]))


def due_dates(first_due: date, count: int, frequency: str) -> list[date]:
    if frequency not in FREQUENCIES:
        raise ValueError("frequência inválida")
    out = []
    for i in range(count):
        if frequency == "weekly":
            out.append(first_due + timedelta(weeks=i))
        elif frequency == "biweekly":
            out.append(first_due + timedelta(days=14 * i))
        else:
            out.append(add_months(first_due, i, anchor_day=first_due.day))
    return out


def term_months(start: date, last_due: date) -> Decimal:
    """Prazo em meses (fração por dias/30) entre a data do contrato e o último vencimento."""
    days = (last_due - start).days
    return (Decimal(days) / Decimal(30)).quantize(Decimal("0.0001"))


@dataclass
class ContractPlan:
    total_due: Decimal
    interest_total: Decimal
    months: Decimal
    installments: list[tuple[int, date, Decimal]]
    effective_monthly_rate: Decimal  # % a.m. equivalente simples
    over_legal_cap: bool


def plan_contract(
    principal: Decimal,
    monthly_rate: Decimal,
    count: int,
    frequency: str,
    start: date,
    first_due: date,
    legal_cap: Decimal,
    interest_mode: str = "simple_monthly",
) -> ContractPlan:
    if principal <= 0:
        raise ValueError("o valor contratado deve ser positivo")
    if not 1 <= count <= 120:
        raise ValueError("número de parcelas deve estar entre 1 e 120")
    if first_due < start:
        raise ValueError("o primeiro vencimento não pode ser antes da data do contrato")
    if monthly_rate < 0:
        raise ValueError("taxa não pode ser negativa")
    dates = due_dates(first_due, count, frequency)
    months = max(term_months(start, dates[-1]), Decimal("0"))
    if interest_mode == "none" or monthly_rate == 0:
        interest = Decimal("0.00")
        monthly_rate = Decimal("0")
    else:
        interest = q(principal * (monthly_rate / Decimal(100)) * months)
    total = q(principal + interest)
    base = (total / count).quantize(CENT, rounding=ROUND_DOWN)
    amounts = [base] * count
    amounts[-1] = q(total - base * (count - 1))  # diferença de centavos vai para a última parcela
    return ContractPlan(
        total_due=total,
        interest_total=interest,
        months=months,
        installments=[(i + 1, dates[i], amounts[i]) for i in range(count)],
        effective_monthly_rate=monthly_rate,
        over_legal_cap=monthly_rate > legal_cap,
    )


def allocate(amount: Decimal, open_installments: list[tuple[str, Decimal]]) -> list[tuple[str, Decimal]]:
    """Distribui um pagamento nas parcelas em aberto, da mais antiga para a mais nova.
    Recusa pagamento maior que o saldo (evita crédito fantasma)."""
    if amount <= 0:
        raise ValueError("o valor do pagamento deve ser positivo")
    total_open = sum((o for _, o in open_installments), Decimal("0"))
    if amount > total_open:
        raise ValueError(f"pagamento (R$ {amount}) maior que o saldo em aberto (R$ {total_open})")
    out = []
    left = amount
    for inst_id, open_amt in open_installments:
        if left <= 0:
            break
        if open_amt <= 0:
            continue
        take = min(left, open_amt)
        out.append((inst_id, take))
        left -= take
    return out


def brl(value: Decimal | None) -> str:
    if value is None:
        return "—"
    s = f"{q(value):,.2f}"
    return "R$ " + s.replace(",", "X").replace(".", ",").replace("X", ".")

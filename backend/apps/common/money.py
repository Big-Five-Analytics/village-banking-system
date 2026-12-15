"""Deterministic money arithmetic. Amounts are Decimals with 2 places (ngwee); rounding is ROUND_HALF_UP."""

from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def allocate_pro_rata(total: Decimal, weights: dict) -> dict:
    """Split `total` across keys in proportion to `weights`, to the cent, summing exactly to `total`.

    Uses the largest-remainder method; ties go to the key that sorts first, so results are repeatable.
    Works for negative totals (e.g. when group expenses exceed interest income).
    """
    total = money(total)
    weight_sum = sum((Decimal(w) for w in weights.values()), ZERO)
    if not weights or weight_sum <= 0 or total == 0:
        return {k: ZERO for k in weights}
    sign = -1 if total < 0 else 1
    cents = int((abs(total) / CENT).to_integral_value())
    shares, remainders = {}, []
    for key, weight in weights.items():
        exact = Decimal(cents) * Decimal(weight) / weight_sum
        whole = int(exact.to_integral_value(rounding=ROUND_DOWN))
        shares[key] = whole
        remainders.append((exact - whole, str(key), key))
    leftover = cents - sum(shares.values())
    for _, _, key in sorted(remainders, key=lambda r: (-r[0], r[1]))[:leftover]:
        shares[key] += 1
    return {k: (Decimal(v) * CENT * sign).quantize(CENT) for k, v in shares.items()}


def format_amount(amount: Decimal, currency: str = "ZMW") -> str:
    prefix = "K" if currency == "ZMW" else f"{currency} "
    sign = "-" if amount < 0 else ""
    return f"{sign}{prefix}{abs(money(amount)):,.2f}"

"""Pure calculations: money allocation and the share-out formula (SDD Appendix C worked examples)."""

from decimal import Decimal as D

import pytest

from apps.common.exceptions import DomainError
from apps.common.money import allocate_pro_rata, format_amount, money
from apps.shareouts.services import MemberInput, calculate

BASE = {"interest_income": D("0"), "expenses": D("0"), "distribution": "distribute",
        "offset_principal": True, "offset_interest": True}


def test_rounding_is_half_up():
    assert money("2.345") == D("2.35")
    assert money("2.344") == D("2.34")
    assert format_amount(D("1234.5")) == "K1,234.50"


def test_pro_rata_split_always_sums_to_total():
    shares = allocate_pro_rata(D("100.00"), {"a": 1, "b": 1, "c": 1})
    assert sum(shares.values()) == D("100.00")
    assert sorted(shares.values()) == [D("33.33"), D("33.33"), D("33.34")]
    # Repeatable: the same inputs always give the extra cent to the same member.
    assert shares == allocate_pro_rata(D("100.00"), {"c": 1, "a": 1, "b": 1})


def test_pro_rata_handles_a_loss():
    shares = allocate_pro_rata(D("-10.00"), {"a": 1, "b": 3})
    assert shares == {"a": D("-2.50"), "b": D("-7.50")}


def test_appendix_c_offsets_debt_from_savings():
    # K3,000 savings, K800 principal and K50 interest still owed -> K2,150 paid out.
    result = calculate([MemberInput("m", D("3000"), D("800"), D("50"))], **BASE)
    row = result["rows"][0]
    assert row.gross == D("3000.00")
    assert (row.interest_offset, row.principal_offset) == (D("50.00"), D("800.00"))
    assert row.net_payable == D("2150.00")
    assert row.residual_principal == row.residual_interest == D("0.00")


def test_appendix_c_residual_debt_is_kept_not_written_off():
    # K2,000 gross against K2,500 owed -> nothing paid, K500 still owed.
    result = calculate([MemberInput("m", D("2000"), D("2400"), D("100"))], **BASE)
    row = result["rows"][0]
    assert row.net_payable == D("0.00")
    assert row.residual_principal + row.residual_interest == D("500.00")
    assert row.interest_offset == D("100.00")  # interest is cleared first
    assert result["total_residual_debt"] == D("500.00")


def test_surplus_is_shared_in_proportion_to_savings():
    members = [MemberInput("a", D("1000")), MemberInput("b", D("3000"))]
    result = calculate(members, **{**BASE, "interest_income": D("120"), "expenses": D("20")})
    shares = {r.key: r.surplus_share for r in result["rows"]}
    assert shares == {"a": D("25.00"), "b": D("75.00")}
    assert result["surplus_retained"] == D("0.00")
    assert result["total_net_payable"] == D("4100.00")


def test_retained_interest_is_not_paid_out():
    members = [MemberInput("a", D("1000"))]
    result = calculate(members, **{**BASE, "interest_income": D("100"), "distribution": "retain"})
    assert result["rows"][0].net_payable == D("1000.00")
    assert result["surplus_retained"] == D("100.00")


def test_offsets_can_be_switched_off():
    result = calculate([MemberInput("m", D("3000"), D("800"), D("50"))],
                       **{**BASE, "offset_principal": False, "offset_interest": False})
    row = result["rows"][0]
    assert row.net_payable == D("3000.00")
    assert row.residual_principal == D("800.00")


def test_expenses_larger_than_a_members_share_are_refused():
    with pytest.raises(DomainError) as exc:
        calculate([MemberInput("m", D("10"))], **{**BASE, "expenses": D("50")})
    assert exc.value.code == "NEGATIVE_SHARE"

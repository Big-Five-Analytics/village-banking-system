"""Double-entry posting (SDD 8.3).

Chart of accounts per group (illustrative, pending an accounting adviser's sign-off, OD-22):

  1000 Cash and mobile money (recorded)   asset
  1100 Loans to members                   asset      (sub-ledger by member and loan)
  1200 Interest receivable                asset      (sub-ledger by member and loan)
  2000 Member savings                     liability  (sub-ledger by member)
  2100 Share-out payable                  liability  (sub-ledger by member)
  3000 Group surplus                      equity
  4000 Interest income                    income
  5000 Group expenses                     expense

"Cash" is the balance recorded in VillageCycle; it is not confirmed with any provider (FR-FIN-018).
"""

from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.common.exceptions import Conflict, DomainError
from apps.common.money import ZERO, money

from .models import JournalEntry, JournalLine, LedgerAccount

CASH = "1000"
LOANS = "1100"
INTEREST_RECEIVABLE = "1200"
MEMBER_SAVINGS = "2000"
SHAREOUT_PAYABLE = "2100"
SURPLUS = "3000"
INTEREST_INCOME = "4000"
EXPENSES = "5000"

CHART = [
    (CASH, "Cash and mobile money (recorded)", LedgerAccount.Type.ASSET),
    (LOANS, "Loans to members", LedgerAccount.Type.ASSET),
    (INTEREST_RECEIVABLE, "Interest receivable", LedgerAccount.Type.ASSET),
    (MEMBER_SAVINGS, "Member savings", LedgerAccount.Type.LIABILITY),
    (SHAREOUT_PAYABLE, "Share-out payable", LedgerAccount.Type.LIABILITY),
    (SURPLUS, "Group surplus", LedgerAccount.Type.EQUITY),
    (INTEREST_INCOME, "Interest income", LedgerAccount.Type.INCOME),
    (EXPENSES, "Group expenses", LedgerAccount.Type.EXPENSE),
]


@dataclass
class Line:
    account: str
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    membership: object = None
    loan: object = None


def Dr(account, amount, **dims) -> Line:
    return Line(account, debit=money(amount), **dims)


def Cr(account, amount, **dims) -> Line:
    return Line(account, credit=money(amount), **dims)


def ensure_chart(group) -> dict[str, LedgerAccount]:
    accounts = {a.code: a for a in LedgerAccount.objects.filter(group=group)}
    for code, name, kind in CHART:
        if code not in accounts:
            accounts[code], _ = LedgerAccount.objects.get_or_create(
                group=group, code=code, defaults={"name": name, "account_type": kind}
            )
    return accounts


def post(group, *, cycle, description: str, source, lines: list[Line], actor, entry_date=None) -> JournalEntry:
    """Post a balanced journal entry. Must be called inside the caller's transaction."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("Journal posting must happen inside the business transaction")
    lines = [l for l in lines if l.debit or l.credit]
    if not lines:
        raise DomainError("EMPTY_JOURNAL", "Nothing to post")
    for line in lines:
        if line.debit < 0 or line.credit < 0 or (line.debit and line.credit):
            raise DomainError("INVALID_JOURNAL_LINE", "Each journal line must be a positive debit or a positive credit")
    debits = sum((l.debit for l in lines), ZERO)
    credits = sum((l.credit for l in lines), ZERO)
    if debits != credits:  # BR-031
        raise DomainError("UNBALANCED_JOURNAL", f"Debits {debits} do not equal credits {credits}")
    accounts = ensure_chart(group)
    entry = JournalEntry.objects.create(
        group=group,
        cycle=cycle,
        entry_date=entry_date or timezone.localdate(),
        description=description[:255],
        source_type=type(source).__name__,
        source_id=str(source.pk),
        created_by=actor,
    )
    JournalLine.objects.bulk_create([
        JournalLine(
            entry=entry, account=accounts[l.account], debit=l.debit, credit=l.credit,
            membership=l.membership, loan=l.loan,
        )
        for l in lines
    ])
    return entry


def reverse(entry: JournalEntry, *, actor, reason: str) -> JournalEntry:
    """Post the mirror image of an entry. The original stays visible (BR-017)."""
    if JournalEntry.objects.filter(reverses=entry).exists():
        raise Conflict("ALREADY_REVERSED", "This entry has already been reversed")
    if entry.reverses_id is not None:
        raise DomainError("REVERSAL_OF_REVERSAL", "A reversal cannot itself be reversed; post a new entry instead")
    mirror = JournalEntry.objects.create(
        group=entry.group, cycle=entry.cycle, entry_date=timezone.localdate(),
        description=f"Reversal: {entry.description}"[:255], source_type=entry.source_type,
        source_id=entry.source_id, reverses=entry, reason=reason, created_by=actor,
    )
    JournalLine.objects.bulk_create([
        JournalLine(entry=mirror, account=l.account, debit=l.credit, credit=l.debit, membership=l.membership, loan=l.loan)
        for l in entry.lines.all()
    ])
    return mirror


def balance(group, code: str, *, cycle=None, membership=None, loan=None) -> Decimal:
    """Balance in the account's normal direction, derived only from posted lines (BR-032)."""
    filters = Q(entry__group=group, account__code=code)
    if cycle is not None:
        filters &= Q(entry__cycle=cycle)
    if membership is not None:
        filters &= Q(membership=membership)
    if loan is not None:
        filters &= Q(loan=loan)
    totals = JournalLine.objects.filter(filters).aggregate(d=Sum("debit"), c=Sum("credit"))
    debit, credit = totals["d"] or ZERO, totals["c"] or ZERO
    debit_normal = code[0] in ("1", "5")
    return money(debit - credit if debit_normal else credit - debit)


def trial_balance(group) -> dict:
    accounts = ensure_chart(group)
    rows = []
    for code, account in sorted(accounts.items()):
        totals = JournalLine.objects.filter(entry__group=group, account=account).aggregate(d=Sum("debit"), c=Sum("credit"))
        rows.append({
            "code": code, "name": account.name, "type": account.account_type,
            "debits": money(totals["d"] or ZERO), "credits": money(totals["c"] or ZERO),
            "balance": balance(group, code),
        })
    total_d = sum((r["debits"] for r in rows), ZERO)
    total_c = sum((r["credits"] for r in rows), ZERO)
    return {"accounts": rows, "total_debits": total_d, "total_credits": total_c, "balanced": total_d == total_c}

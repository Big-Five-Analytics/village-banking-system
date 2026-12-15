"""Scheduled reminders: declaration deadlines, savings due or overdue, loans falling due (SDD 13.4).

Each reminder carries a dedupe key, so running the job hourly sends each reminder once.
"""

from datetime import date, timedelta

from django.db import transaction

from apps.common.money import ZERO, money
from apps.cycles.models import ContributionObligation, CycleMember, CyclePeriod, MemberPeriodDeclaration, SavingsCycle
from apps.loans.models import Loan
from apps.loans.services import outstanding
from apps.payments.services import paid_by_obligation

from . import events

DUE_SOON_DAYS = 3


def send_reminders(today: date) -> dict:
    counts = {"declaration": 0, "due_soon": 0, "overdue": 0, "loan_due": 0}
    soon = today + timedelta(days=DUE_SOON_DAYS)
    active_cycles = SavingsCycle.objects.filter(status=SavingsCycle.Status.ACTIVE)

    with transaction.atomic():
        periods = CyclePeriod.objects.filter(
            cycle__in=active_cycles, status=CyclePeriod.Status.OPEN,
            declaration_deadline__gte=today, declaration_deadline__lte=soon,
        ).select_related("cycle__group")
        for period in periods:
            declared = set(MemberPeriodDeclaration.objects.filter(period=period).values_list("cycle_member_id", flat=True))
            for cm in CycleMember.objects.filter(cycle=period.cycle, status=CycleMember.Status.ACTIVE).select_related(
                "membership__user", "cycle__group"
            ):
                if cm.pk not in declared and cm.membership.status == "active":
                    events.declaration_reminder(period, cm)
                    counts["declaration"] += 1

        obligations = list(
            ContributionObligation.objects.filter(
                cycle_member__cycle__in=active_cycles, cycle_member__status=CycleMember.Status.ACTIVE,
                cycle_member__membership__status="active", amount_due__gt=0, due_date__lte=soon,
            ).select_related("cycle_member__membership__user", "cycle_member__cycle__group")
        )
        paid = paid_by_obligation([o.pk for o in obligations])
        for o in obligations:
            balance = money(o.amount_due) - paid.get(o.pk, ZERO)
            if balance <= 0:
                continue
            stage = "overdue" if o.due_date < today else "due_soon"
            events.contribution_reminder(o, balance=balance, stage=stage)
            counts[stage] += 1

        loans = Loan.objects.filter(
            cycle__in=active_cycles, status=Loan.Status.ACTIVE, due_date__gte=today, due_date__lte=soon,
        ).select_related("cycle_member__membership__user", "group")
        for loan in loans:
            principal, interest = outstanding(loan)
            if principal + interest > 0:
                events.loan_repayment_reminder(loan, balance=principal + interest)
                counts["loan_due"] += 1
    return counts

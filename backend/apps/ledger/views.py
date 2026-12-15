from decimal import Decimal

from django.db import transaction
from rest_framework import serializers
from rest_framework.response import Response

from apps.audit.models import AuditLog
from apps.audit.services import record
from apps.common.exceptions import DomainError
from apps.common.idempotency import idempotent
from apps.common.money import money
from apps.cycles.models import SavingsCycle
from apps.cycles.services import lock_cycle, require_cycle_status
from apps.cycles.views import CycleScopedView
from apps.groups.permissions import GroupScopedView, Perm

from . import services as ledger
from .models import Expense, JournalEntry


class JournalEntrySerializer(serializers.ModelSerializer):
    lines = serializers.SerializerMethodField()
    reversed = serializers.SerializerMethodField()

    class Meta:
        model = JournalEntry
        fields = ["id", "entry_date", "description", "source_type", "source_id", "reverses", "reversed", "reason",
                  "lines", "created_at"]

    def get_lines(self, obj):
        return [
            {"account": l.account.code, "account_name": l.account.name, "debit": l.debit, "credit": l.credit,
             "membership_id": l.membership_id, "loan_id": l.loan_id}
            for l in obj.lines.all()
        ]

    def get_reversed(self, obj):
        return hasattr(obj, "reversed_by")


class TrialBalanceView(GroupScopedView):
    def get(self, request, group_id):
        self.require(Perm.VIEW_LEDGER)
        return Response(ledger.trial_balance(self.group))


class JournalView(GroupScopedView):
    def get(self, request, group_id):
        self.require(Perm.VIEW_LEDGER)
        qs = (
            JournalEntry.objects.filter(group=self.group)
            .select_related("reversed_by")
            .prefetch_related("lines__account")
            .order_by("-created_at")
        )
        if cycle_id := request.query_params.get("cycle"):
            qs = qs.filter(cycle_id=cycle_id)
        return Response(JournalEntrySerializer(qs[:200], many=True).data)


class ExpenseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Expense
        fields = ["id", "cycle", "amount", "category", "description", "expense_date", "reference", "created_at"]


class ExpenseListView(CycleScopedView):
    class Input(serializers.Serializer):
        amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
        category = serializers.CharField(max_length=60)
        description = serializers.CharField(max_length=255)
        expense_date = serializers.DateField()
        reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")

    def get(self, request, group_id, cycle_id):
        return Response(ExpenseSerializer(self.cycle.expenses.order_by("-expense_date"), many=True).data)

    @idempotent
    def post(self, request, group_id, cycle_id):
        self.require(Perm.RECORD_EXPENSES)
        self.require_writable()
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        amount = money(v["amount"])
        with transaction.atomic():
            cycle = lock_cycle(self.cycle.pk)
            require_cycle_status(cycle, SavingsCycle.Status.ACTIVE, SavingsCycle.Status.CLOSING)
            cash = ledger.balance(self.group, ledger.CASH, cycle=cycle)
            if amount > cash:
                raise DomainError("INSUFFICIENT_RECORDED_CASH", f"Recorded group cash is only {cash}")
            expense = Expense(group=self.group, cycle=cycle, recorded_by=request.user, **{**v, "amount": amount})
            expense.journal_entry = ledger.post(
                self.group, cycle=cycle, description=f"Expense: {v['description']}", source=expense,
                lines=[ledger.Dr(ledger.EXPENSES, amount), ledger.Cr(ledger.CASH, amount)],
                actor=request.user, entry_date=v["expense_date"],
            )
            expense.save()
            record(request.user, "expense.recorded", expense, group=self.group, request=request, amount=amount)
        return Response(ExpenseSerializer(expense).data, status=201)


class GroupAuditView(GroupScopedView):
    def get(self, request, group_id):
        self.require(Perm.VIEW_AUDIT)
        rows = AuditLog.objects.filter(group=self.group).select_related("actor").order_by("-created_at")[:200]
        return Response([
            {"id": str(a.id), "at": a.created_at, "actor": a.actor.full_name if a.actor else None, "action": a.action,
             "entity_type": a.entity_type, "entity_id": a.entity_id, "reason": a.reason, "metadata": a.metadata}
            for a in rows
        ])

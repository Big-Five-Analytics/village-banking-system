from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from rest_framework import serializers
from rest_framework.response import Response

from apps.common.exceptions import DomainError, NotFound
from apps.common.idempotency import idempotent
from apps.common.money import ZERO, money
from apps.groups.permissions import GroupScopedView, Perm

from . import services
from .models import ContributionObligation, CycleMember, CyclePeriod, GroupRuleVersion, MemberPeriodDeclaration, SavingsCycle
from .rules import RuleConfigSerializer


def _get(qs, pk, what):
    obj = qs.filter(pk=pk).first()
    if obj is None:
        raise NotFound(what)
    return obj


# --- Rules ----------------------------------------------------------------------------------------

class RuleVersionSerializer(serializers.ModelSerializer):
    class Meta:
        model = GroupRuleVersion
        fields = ["id", "version_number", "status", "configuration", "published_at", "created_at"]


class RuleVersionListView(GroupScopedView):
    def get(self, request, group_id):
        qs = self.group.rule_versions.order_by("-version_number")
        if not self.has(Perm.MANAGE_RULES):
            qs = qs.filter(status=GroupRuleVersion.Status.PUBLISHED)
        return Response(RuleVersionSerializer(qs, many=True).data)

    def post(self, request, group_id):
        self.require(Perm.MANAGE_RULES)
        self.require_writable()
        version = services.create_rule_draft(self.group, request.user, dict(request.data), request=request)
        return Response(RuleVersionSerializer(version).data, status=201)


class RuleVersionDetailView(GroupScopedView):
    def get(self, request, group_id, version_id):
        version = _get(self.group.rule_versions, version_id, "Rule version")
        if version.status == GroupRuleVersion.Status.DRAFT:
            self.require(Perm.MANAGE_RULES)
        body = RuleVersionSerializer(version).data
        body["joining_conditions"] = services.joining_conditions(version)
        return Response(body)

    def patch(self, request, group_id, version_id):
        self.require(Perm.MANAGE_RULES)
        version = _get(self.group.rule_versions, version_id, "Rule version")
        services.update_rule_draft(version, request.user, dict(request.data), request=request)
        return Response(RuleVersionSerializer(version).data)


class PublishRuleVersionView(GroupScopedView):
    def post(self, request, group_id, version_id):
        self.require(Perm.MANAGE_RULES)
        self.require_writable()
        version = _get(self.group.rule_versions, version_id, "Rule version")
        services.publish_rule_version(version, request.user, request=request)
        return Response(RuleVersionSerializer(version).data)


class RuleDefaultsView(GroupScopedView):
    def get(self, request, group_id):
        return Response(services.rule_config.default_config())


# --- Cycles ---------------------------------------------------------------------------------------

class PeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = CyclePeriod
        fields = ["id", "number", "start_date", "end_date", "declaration_deadline", "due_date", "status", "closed_at"]


class CycleSerializer(serializers.ModelSerializer):
    rule_version_number = serializers.IntegerField(source="rule_version.version_number", read_only=True)
    configuration = serializers.JSONField(source="rule_version.configuration", read_only=True)
    periods = PeriodSerializer(many=True, read_only=True)

    class Meta:
        model = SavingsCycle
        fields = [
            "id", "name", "start_date", "end_date", "status", "rule_version", "rule_version_number", "configuration",
            "periods", "activated_at", "closing_started_at", "completed_at", "created_at",
        ]


class CycleScopedView(GroupScopedView):
    cycle: SavingsCycle

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.cycle = _get(
            SavingsCycle.objects.select_related("rule_version", "group").filter(group=self.group), kwargs["cycle_id"], "Cycle"
        )

    def my_cycle_member(self, required=True) -> CycleMember | None:
        cm = CycleMember.objects.filter(cycle=self.cycle, membership=self.membership).first()
        if cm is None and required:
            raise DomainError("NOT_IN_CYCLE", "You have not joined this cycle. Accept its rules first.", status=403)
        return cm


class CycleListView(GroupScopedView):
    class Input(serializers.Serializer):
        name = serializers.CharField(max_length=120)
        start_date = serializers.DateField()

    def get(self, request, group_id):
        qs = self.group.cycles.select_related("rule_version").prefetch_related("periods").order_by("-start_date")
        return Response(CycleSerializer(qs, many=True).data)

    def post(self, request, group_id):
        self.require(Perm.MANAGE_CYCLES)
        self.require_writable()
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        cycle = services.create_cycle(self.group, request.user, request=request, **data.validated_data)
        return Response(CycleSerializer(cycle).data, status=201)


class CycleDetailView(CycleScopedView):
    def get(self, request, group_id, cycle_id):
        body = CycleSerializer(self.cycle).data
        cm = self.my_cycle_member(required=False)
        body["joined"] = cm is not None
        body["member_count"] = self.cycle.members.filter(status=CycleMember.Status.ACTIVE).count()
        return Response(body)


class AcceptCycleRulesView(CycleScopedView):
    class Input(serializers.Serializer):
        accept = serializers.BooleanField()

    def post(self, request, group_id, cycle_id):
        self.require_writable()
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        if not data.validated_data["accept"]:
            raise DomainError("RULES_NOT_ACCEPTED", "Read and accept the cycle rules to join")
        cm = services.accept_cycle_rules(self.cycle, self.membership, request=request)
        return Response({"cycle_member_id": str(cm.id), "rules_accepted_at": cm.rules_accepted_at}, status=201)


class ActivateCycleView(CycleScopedView):
    def post(self, request, group_id, cycle_id):
        self.require(Perm.MANAGE_CYCLES)
        self.require_writable()
        cycle = services.activate_cycle(self.cycle, request.user, request=request)
        return Response(CycleSerializer(cycle).data)


class StartClosingView(CycleScopedView):
    """Ends normal activity so the treasurer can prepare the share-out (SRS 7.6)."""

    def post(self, request, group_id, cycle_id):
        self.require(Perm.MANAGE_CYCLES)
        with transaction.atomic():
            cycle = services.lock_cycle(self.cycle.pk)
            services.require_cycle_status(cycle, SavingsCycle.Status.ACTIVE)
            open_periods = cycle.periods.filter(status=CyclePeriod.Status.OPEN).count()
            if open_periods:
                raise DomainError("PERIODS_OPEN", f"{open_periods} period(s) are still open. Close them first.", status=409)
            from django.utils import timezone

            from apps.audit.services import record

            cycle.status = SavingsCycle.Status.CLOSING
            cycle.closing_started_at = timezone.now()
            cycle.save(update_fields=["status", "closing_started_at"])
            record(request.user, "cycle.closing_started", cycle, group=self.group, request=request)
        return Response(CycleSerializer(cycle).data)


class ClosePeriodView(CycleScopedView):
    """Close a period: assesses that period's interest on active loans, then locks the period."""

    @idempotent
    def post(self, request, group_id, cycle_id, period_id):
        from apps.loans.services import close_period

        self.require(Perm.ASSESS_INTEREST)
        self.require_writable()
        period = _get(self.cycle.periods, period_id, "Period")
        result = close_period(self.cycle, period, request.user, request=request)
        return Response(result)


# --- Declarations ---------------------------------------------------------------------------------

class DeclarationSerializer(serializers.ModelSerializer):
    class Meta:
        model = MemberPeriodDeclaration
        fields = [
            "id", "period", "declared_savings", "requested_borrowing", "planned_principal", "planned_interest",
            "revision", "created_at", "updated_at",
        ]


class DeclarationInput(serializers.Serializer):
    amount = {"max_digits": 14, "decimal_places": 2, "min_value": Decimal("0")}
    declared_savings = serializers.DecimalField(**amount)
    requested_borrowing = serializers.DecimalField(**amount, default=ZERO)
    planned_principal = serializers.DecimalField(**amount, default=ZERO)
    planned_interest = serializers.DecimalField(**amount, default=ZERO)


class MyDeclarationView(CycleScopedView):
    def get(self, request, group_id, cycle_id, period_id):
        period = _get(self.cycle.periods, period_id, "Period")
        cm = self.my_cycle_member()
        declaration = MemberPeriodDeclaration.objects.filter(cycle_member=cm, period=period).first()
        if declaration is None:
            raise NotFound("Declaration")
        return Response(DeclarationSerializer(declaration).data)

    def put(self, request, group_id, cycle_id, period_id):
        self.require_writable()
        period = _get(self.cycle.periods, period_id, "Period")
        data = DeclarationInput(data=request.data)
        data.is_valid(raise_exception=True)
        declaration = services.submit_declaration(
            self.my_cycle_member(), period, {k: money(v) for k, v in data.validated_data.items()}, request.user, request=request
        )
        return Response(DeclarationSerializer(declaration).data)


class PeriodDeclarationsView(CycleScopedView):
    """Officers see every member's declarations for planning (FR-CYC-014)."""

    def get(self, request, group_id, cycle_id, period_id):
        self.require(Perm.VIEW_MEMBER_FINANCES)
        period = _get(self.cycle.periods, period_id, "Period")
        rows = []
        for d in period.declarations.select_related("cycle_member__membership__user"):
            item = DeclarationSerializer(d).data
            item["member_name"] = d.cycle_member.membership.user.full_name
            item["membership_id"] = str(d.cycle_member.membership_id)
            rows.append(item)
        totals = period.declarations.aggregate(
            declared_savings=Sum("declared_savings"), requested_borrowing=Sum("requested_borrowing")
        )
        return Response({
            "period": PeriodSerializer(period).data,
            "declarations": rows,
            "totals": {k: money(v or 0) for k, v in totals.items()},
        })


# --- Obligations and member statements ------------------------------------------------------------

def obligation_rows(qs) -> list[dict]:
    from apps.payments.services import paid_by_obligation

    obligations = list(qs.select_related("period", "cycle_member__membership__user"))
    paid = paid_by_obligation([o.id for o in obligations])
    rows = []
    for o in obligations:
        amount_paid = paid.get(o.id, ZERO)
        rows.append({
            "id": str(o.id),
            "period_number": o.period.number,
            "period_id": str(o.period_id),
            "membership_id": str(o.cycle_member.membership_id),
            "member_name": o.cycle_member.membership.user.full_name,
            "amount_due": money(o.amount_due),
            "amount_paid": amount_paid,
            "balance": max(ZERO, money(o.amount_due) - amount_paid),
            "due_date": o.due_date,
            "status": services.obligation_status(money(o.amount_due), amount_paid, o.due_date),
        })
    return rows


class ObligationsView(CycleScopedView):
    def get(self, request, group_id, cycle_id):
        qs = ContributionObligation.objects.filter(cycle_member__cycle=self.cycle).order_by(
            "period__number", "cycle_member__membership__user__full_name"
        )
        if request.query_params.get("mine") == "true" or not self.has(Perm.VIEW_MEMBER_FINANCES):
            qs = qs.filter(cycle_member__membership=self.membership)
        return Response(obligation_rows(qs))


class MyCycleSummaryView(CycleScopedView):
    """A member's own position, derived from the ledger (FR-FIN-012)."""

    def get(self, request, group_id, cycle_id):
        from apps.loans.services import member_position

        cm = self.my_cycle_member()
        return Response(member_position(cm))

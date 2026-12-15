from decimal import Decimal

from rest_framework import serializers
from rest_framework.response import Response

from apps.common.exceptions import NotFound
from apps.common.idempotency import idempotent
from apps.cycles.views import CycleScopedView
from apps.groups.permissions import GroupScopedView, Perm
from apps.payments.models import Provider

from . import services
from .models import Loan, LoanApplication


class ApplicationSerializer(serializers.ModelSerializer):
    member_name = serializers.CharField(source="cycle_member.membership.user.full_name", read_only=True)
    membership_id = serializers.UUIDField(source="cycle_member.membership_id", read_only=True)
    decisions = serializers.SerializerMethodField()
    loan_id = serializers.SerializerMethodField()

    class Meta:
        model = LoanApplication
        fields = ["id", "cycle", "membership_id", "member_name", "requested_amount", "term_periods", "purpose",
                  "status", "decisions", "loan_id", "decided_at", "created_at"]

    def get_decisions(self, obj):
        return [
            {"approver": d.approver.full_name, "decision": d.decision, "approved_amount": d.approved_amount,
             "reason": d.reason, "at": d.created_at}
            for d in obj.decisions.select_related("approver").order_by("created_at")
        ]

    def get_loan_id(self, obj):
        loan = Loan.objects.filter(application=obj).only("id").first()
        return str(loan.id) if loan else None


class CapacityView(CycleScopedView):
    def get(self, request, group_id, cycle_id):
        capacity = services.lending_capacity(self.cycle)
        if not self.has(Perm.VIEW_LEDGER):
            # Members see what they may ask for; officers see the full working (FR-LOAN-003).
            capacity = {k: capacity[k] for k in ("available", "lending_enabled")}
        return Response(capacity)


class ApplicationListView(CycleScopedView):
    class Input(serializers.Serializer):
        amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
        term_periods = serializers.IntegerField(min_value=1)
        purpose = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

    def get(self, request, group_id, cycle_id):
        qs = LoanApplication.objects.filter(cycle=self.cycle).select_related(
            "cycle_member__membership__user"
        ).order_by("-created_at")
        if request.query_params.get("mine") == "true" or not (
            self.has(Perm.APPROVE_LOANS) or self.has(Perm.VIEW_MEMBER_FINANCES)
        ):
            qs = qs.filter(cycle_member__membership=self.membership)
        if status := request.query_params.get("status"):
            qs = qs.filter(status=status)
        return Response(ApplicationSerializer(qs, many=True).data)

    @idempotent
    def post(self, request, group_id, cycle_id):
        self.require_writable()
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        application = services.apply_for_loan(self.my_cycle_member(), request.user, request=request, **data.validated_data)
        return Response(ApplicationSerializer(application).data, status=201)


class DecideApplicationView(GroupScopedView):
    decision = ""

    class Input(serializers.Serializer):
        amount = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True)
        reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")

    @idempotent
    def post(self, request, group_id, application_id):
        self.require(Perm.APPROVE_LOANS)
        self.require_writable()
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        application, loan = services.decide_application(
            self.group, application_id, request.user, approve=self.decision == "approve",
            amount=data.validated_data.get("amount"), reason=data.validated_data["reason"], request=request,
        )
        body = ApplicationSerializer(application).data
        body["loan"] = services.loan_data(loan) if loan else None
        return Response(body)


class WithdrawApplicationView(GroupScopedView):
    def post(self, request, group_id, application_id):
        application = LoanApplication.objects.filter(
            group=self.group, pk=application_id, cycle_member__membership=self.membership
        ).first()
        if application is None:
            raise NotFound("Loan application")
        services.withdraw_application(application, request.user, request=request)
        return Response(ApplicationSerializer(application).data)


class LoanListView(CycleScopedView):
    def get(self, request, group_id, cycle_id):
        qs = Loan.objects.filter(cycle=self.cycle).select_related("cycle_member__membership__user").order_by("-approved_at")
        if request.query_params.get("mine") == "true" or not self.has(Perm.VIEW_MEMBER_FINANCES):
            qs = qs.filter(cycle_member__membership=self.membership)
        return Response([services.loan_data(l) for l in qs])


class LoanDetailView(GroupScopedView):
    def get(self, request, group_id, loan_id):
        loan = Loan.objects.select_related("cycle_member__membership__user").filter(group=self.group, pk=loan_id).first()
        if loan is None or (
            loan.cycle_member.membership_id != self.membership.id and not self.has(Perm.VIEW_MEMBER_FINANCES)
        ):
            raise NotFound("Loan")
        body = services.loan_data(loan)
        body["interest_assessments"] = [
            {"period": a.period.number, "method": a.method, "basis": a.basis_amount, "rate_percent": a.rate_percent,
             "amount": a.amount}
            for a in loan.interest_assessments.select_related("period").order_by("period__number")
        ]
        body["repayments"] = [
            {"payment_id": str(a.payment_id), "type": a.allocation_type, "amount": a.amount,
             "date": a.payment.payment_date, "reversed": a.reversed_at is not None}
            for a in loan.allocations.select_related("payment").filter(payment__status__in=["verified", "reversed"])
        ]
        return Response(body)


class DisburseLoanView(GroupScopedView):
    class Input(serializers.Serializer):
        provider = serializers.ChoiceField(choices=Provider.choices)
        reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
        disbursed_on = serializers.DateField()

    @idempotent
    def post(self, request, group_id, loan_id):
        self.require(Perm.RECORD_DISBURSEMENTS)
        self.require_writable()
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        loan = services.disburse_loan(self.group, loan_id, request.user, request=request, **data.validated_data)
        return Response(services.loan_data(loan))


class CancelLoanView(GroupScopedView):
    class Input(serializers.Serializer):
        reason = serializers.CharField(max_length=500)

    def post(self, request, group_id, loan_id):
        if not (self.has(Perm.APPROVE_LOANS) or self.has(Perm.RECORD_DISBURSEMENTS)):
            self.require(Perm.APPROVE_LOANS)
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        loan = services.cancel_loan(self.group, loan_id, request.user, data.validated_data["reason"], request=request)
        return Response(services.loan_data(loan))

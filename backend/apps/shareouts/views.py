from rest_framework import serializers
from rest_framework.response import Response

from apps.common.exceptions import NotFound
from apps.common.idempotency import idempotent
from apps.cycles.views import CycleSerializer, CycleScopedView
from apps.groups.permissions import GroupScopedView, Perm
from apps.payments.models import Provider

from . import services
from .models import ShareOutBatch, ShareOutStatement

STATEMENT_FIELDS = [
    "savings", "surplus_share", "gross", "principal_owed", "interest_owed", "interest_offset", "principal_offset",
    "net_payable", "residual_principal", "residual_interest",
]


def statement_data(s: ShareOutStatement) -> dict:
    payout = getattr(s, "payment", None)
    return {
        "id": str(s.id),
        "membership_id": str(s.membership_id),
        "member_name": s.membership.user.full_name,
        **{f: getattr(s, f) for f in STATEMENT_FIELDS},
        "payout": None if payout is None else {
            "amount": payout.amount, "provider": payout.provider, "reference": payout.reference,
            "paid_on": payout.paid_on, "confirmed": payout.confirmed_at is not None,
        },
    }


class BatchSerializer(serializers.ModelSerializer):
    approvals = serializers.SerializerMethodField()

    class Meta:
        model = ShareOutBatch
        fields = [
            "id", "version", "status", "interest_income", "expenses", "surplus", "surplus_distributed",
            "surplus_retained", "total_savings", "total_net_payable", "total_residual_debt", "calculation_hash",
            "inputs", "approvals", "approved_at", "created_at",
        ]

    def get_approvals(self, obj):
        return [{"approver": a.approver.full_name, "at": a.created_at} for a in obj.approvals.select_related("approver")]


class ShareOutView(CycleScopedView):
    def get(self, request, group_id, cycle_id):
        batch = (
            self.cycle.shareout_batches.exclude(status=ShareOutBatch.Status.SUPERSEDED).order_by("-version").first()
        )
        if batch is None:
            raise NotFound("Share-out")
        statements = batch.statements.select_related("membership__user", "payment").order_by("membership__user__full_name")
        if not self.has(Perm.VIEW_MEMBER_FINANCES):
            statements = statements.filter(membership=self.membership)
        body = BatchSerializer(batch).data
        body["statements"] = [statement_data(s) for s in statements]
        return Response(body)


class PrepareShareOutView(CycleScopedView):
    @idempotent
    def post(self, request, group_id, cycle_id):
        self.require(Perm.PREPARE_SHAREOUT)
        batch = services.prepare_batch(self.cycle, request.user, request=request)
        body = BatchSerializer(batch).data
        body["statements"] = [
            statement_data(s) for s in batch.statements.select_related("membership__user").order_by("membership__user__full_name")
        ]
        return Response(body, status=201)


class ApproveShareOutView(GroupScopedView):
    @idempotent
    def post(self, request, group_id, batch_id):
        self.require(Perm.APPROVE_SHAREOUT)
        batch = services.approve_batch(self.group, batch_id, request.user, request=request)
        return Response(BatchSerializer(batch).data)


class RecordPayoutView(GroupScopedView):
    class Input(serializers.Serializer):
        provider = serializers.ChoiceField(choices=Provider.choices)
        reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
        paid_on = serializers.DateField()

    @idempotent
    def post(self, request, group_id, statement_id):
        self.require(Perm.RECORD_SHAREOUT_PAYMENTS)
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        services.record_payout(self.group, statement_id, request.user, request=request, **data.validated_data)
        s = ShareOutStatement.objects.select_related("membership__user", "payment").get(pk=statement_id)
        return Response(statement_data(s), status=201)


class ConfirmPayoutView(GroupScopedView):
    def post(self, request, group_id, statement_id):
        services.confirm_payout(
            self.group, statement_id, request.user,
            is_officer=self.has(Perm.APPROVE_SHAREOUT) or self.has(Perm.RECORD_SHAREOUT_PAYMENTS), request=request,
        )
        s = ShareOutStatement.objects.select_related("membership__user", "payment").get(pk=statement_id)
        return Response(statement_data(s))


class CompleteCycleView(CycleScopedView):
    def post(self, request, group_id, cycle_id):
        self.require(Perm.MANAGE_CYCLES)
        cycle = services.complete_cycle(self.cycle, request.user, request=request)
        return Response(CycleSerializer(cycle).data)

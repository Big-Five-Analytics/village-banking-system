import json
import mimetypes
from decimal import Decimal

from django.http import FileResponse
from rest_framework import serializers
from rest_framework.response import Response

from apps.common.exceptions import Forbidden, NotFound
from apps.common.idempotency import idempotent
from apps.cycles.views import CycleScopedView
from apps.groups.permissions import GroupScopedView, Perm

from . import services
from .models import Payment, PaymentAllocation, Provider


class AllocationSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentAllocation
        fields = ["id", "allocation_type", "obligation", "loan", "amount", "reversed_at"]


class PaymentSerializer(serializers.ModelSerializer):
    member_name = serializers.CharField(source="cycle_member.membership.user.full_name", read_only=True)
    membership_id = serializers.UUIDField(source="cycle_member.membership_id", read_only=True)
    has_evidence = serializers.SerializerMethodField()
    allocations = AllocationSerializer(many=True, read_only=True)
    rejection_reason = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields = [
            "id", "cycle", "membership_id", "member_name", "provider", "provider_reference", "receiving_account",
            "amount", "payment_date", "note", "allocation_intent", "has_evidence", "status", "reviewed_at",
            "rejection_reason", "allocations", "created_at",
        ]

    def get_has_evidence(self, obj):
        return bool(obj.evidence)

    def get_rejection_reason(self, obj):
        if obj.status != Payment.Status.REJECTED:
            return None
        review = obj.reviews.filter(decision="rejected").order_by("-created_at").first()
        return review.reason if review else None


class SubmitPaymentInput(serializers.Serializer):
    provider = serializers.ChoiceField(choices=Provider.choices)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    payment_date = serializers.DateField()
    provider_reference = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    receiving_account = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    allocation_intent = serializers.JSONField(required=False, default=list)
    evidence = serializers.FileField(required=False, allow_null=True, default=None)

    def validate_allocation_intent(self, value):
        if isinstance(value, str):  # multipart forms send JSON as text
            try:
                value = json.loads(value or "[]")
            except ValueError:
                raise serializers.ValidationError("Must be a JSON list")
        if not isinstance(value, list):
            raise serializers.ValidationError("Must be a list")
        return value

    def validate(self, attrs):
        if attrs["provider"] != Provider.CASH and not attrs["provider_reference"].strip():
            raise serializers.ValidationError({"provider_reference": "Enter the transaction reference from the receipt or SMS"})
        return attrs


class PaymentListView(CycleScopedView):
    def get(self, request, group_id, cycle_id):
        qs = (
            Payment.objects.filter(cycle=self.cycle)
            .select_related("cycle_member__membership__user")
            .prefetch_related("allocations")
            .order_by("-created_at")
        )
        if request.query_params.get("mine") == "true" or not self.has(Perm.VERIFY_PAYMENTS):
            qs = qs.filter(cycle_member__membership=self.membership)
        if status := request.query_params.get("status"):
            qs = qs.filter(status=status)
        return Response(PaymentSerializer(qs[:500], many=True).data)

    @idempotent
    def post(self, request, group_id, cycle_id):
        self.require_writable()
        data = SubmitPaymentInput(data=request.data)
        data.is_valid(raise_exception=True)
        payment = services.submit_payment(self.my_cycle_member(), request.user, request=request, **data.validated_data)
        return Response(PaymentSerializer(payment).data, status=201)


class AllocationInput(serializers.Serializer):
    type = serializers.ChoiceField(choices=PaymentAllocation.Type.choices)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0.01"))
    obligation_id = serializers.UUIDField(required=False, allow_null=True)
    loan_id = serializers.UUIDField(required=False, allow_null=True)


class VerifyInput(serializers.Serializer):
    allocations = AllocationInput(many=True)


class ReasonInput(serializers.Serializer):
    reason = serializers.CharField(max_length=500)


class _PaymentActionView(GroupScopedView):
    def payment_response(self, payment):
        payment = (
            Payment.objects.select_related("cycle_member__membership__user").prefetch_related("allocations").get(pk=payment.pk)
        )
        return Response(PaymentSerializer(payment).data)


class VerifyPaymentView(_PaymentActionView):
    @idempotent
    def post(self, request, group_id, payment_id):
        self.require(Perm.VERIFY_PAYMENTS)
        self.require_writable()
        data = VerifyInput(data=request.data)
        data.is_valid(raise_exception=True)
        payment = services.verify_payment(
            self.group, payment_id, request.user, data.validated_data["allocations"], request=request
        )
        return self.payment_response(payment)


class RejectPaymentView(_PaymentActionView):
    def post(self, request, group_id, payment_id):
        self.require(Perm.VERIFY_PAYMENTS)
        data = ReasonInput(data=request.data)
        data.is_valid(raise_exception=True)
        payment = services.reject_payment(self.group, payment_id, request.user, data.validated_data["reason"], request=request)
        return self.payment_response(payment)


class ReversePaymentView(_PaymentActionView):
    @idempotent
    def post(self, request, group_id, payment_id):
        self.require(Perm.REVERSE_TRANSACTIONS)
        data = ReasonInput(data=request.data)
        data.is_valid(raise_exception=True)
        payment = services.reverse_payment(self.group, payment_id, request.user, data.validated_data["reason"], request=request)
        return self.payment_response(payment)


class PaymentEvidenceView(GroupScopedView):
    """Evidence is personal financial data: only the payer and payment reviewers may open it."""

    def get(self, request, group_id, payment_id):
        payment = Payment.objects.select_related("cycle_member").filter(group=self.group, pk=payment_id).first()
        if payment is None or not payment.evidence:
            raise NotFound("Evidence")
        is_payer = payment.cycle_member.membership_id == self.membership.id
        if not (is_payer or self.has(Perm.VERIFY_PAYMENTS) or self.has(Perm.VIEW_MEMBER_FINANCES)):
            raise Forbidden()
        content_type = mimetypes.guess_type(payment.evidence.name)[0] or "application/octet-stream"
        response = FileResponse(payment.evidence.open("rb"), content_type=content_type)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Disposition"] = "inline"
        return response

"""Group rule configuration.

Open pilot decisions (SRS section 16) are settings rather than hard-coded behaviour. Defaults follow the
SRS baseline and are labelled with the decision they stand in for. A published rule version is
immutable; each cycle is fixed to one version (BR-008, BR-042).
"""

from decimal import Decimal

from rest_framework import serializers

MODEL_TYPES = ["pooled_lending", "pooled_savings", "rotating"]
SUPPORTED_MODEL_TYPES = ["pooled_lending", "pooled_savings"]  # rotating savings: later release


class RuleConfigSerializer(serializers.Serializer):
    model_type = serializers.ChoiceField(choices=MODEL_TYPES, default="pooled_lending")
    contribution_frequency = serializers.ChoiceField(choices=["monthly", "biweekly", "weekly"], default="monthly")
    period_count = serializers.IntegerField(min_value=1, max_value=60, default=6)

    # OD-01: fixed, variable or minimum savings.
    savings_policy = serializers.ChoiceField(choices=["fixed", "variable", "minimum"], default="variable")
    savings_amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0"), default=Decimal("0"))
    declaration_deadline_days = serializers.IntegerField(min_value=0, max_value=60, default=7)
    payment_due_days = serializers.IntegerField(min_value=0, max_value=60, default=27)
    allow_declaration_amendments = serializers.BooleanField(default=True)

    # Lending capacity (SRS 7.5). OD-03, OD-04, OD-05.
    lending_ceiling_percent = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("100"), default=Decimal("100")
    )
    protected_reserve_amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal("0"), default=Decimal("0"))
    relending_enabled = serializers.BooleanField(default=False)
    pending_applications_reserve_capacity = serializers.BooleanField(default=False)
    max_loan_term_periods = serializers.IntegerField(min_value=1, max_value=60, default=6)
    # OD-13 / OD-14: approver count; approvers are never the borrower.
    loan_approvals_required = serializers.IntegerField(min_value=1, max_value=5, default=1)

    # OD-06: interest method. Interest is assessed once per period on each active loan.
    interest_method = serializers.ChoiceField(choices=["flat", "reducing_balance"], default="flat")
    interest_rate_percent = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("100"), default=Decimal("10")
    )

    # Share-out (SRS 7.6). OD-07, OD-09.
    interest_distribution = serializers.ChoiceField(choices=["distribute", "retain"], default="distribute")
    shareout_offset_principal = serializers.BooleanField(default=True)
    shareout_offset_interest = serializers.BooleanField(default=True)
    shareout_approvals_required = serializers.IntegerField(min_value=1, max_value=5, default=2)

    # Payments: may an officer verify a payment they made themselves? (SDD 11.4 maker-checker)
    allow_self_verification = serializers.BooleanField(default=False)

    agreement_text = serializers.CharField(required=False, allow_blank=True, default="", max_length=20000)

    def validate(self, attrs):
        if attrs["model_type"] == "pooled_savings":
            attrs["lending_ceiling_percent"] = Decimal("0")
        if attrs["savings_policy"] in ("fixed", "minimum") and attrs["savings_amount"] <= 0:
            raise serializers.ValidationError({"savings_amount": "Set the savings amount for a fixed or minimum policy"})
        if attrs["max_loan_term_periods"] > attrs["period_count"]:
            raise serializers.ValidationError({"max_loan_term_periods": "Cannot be longer than the cycle"})
        return attrs


def default_config() -> dict:
    s = RuleConfigSerializer(data={})
    s.is_valid(raise_exception=True)
    return to_storable(s.validated_data)


def to_storable(config: dict) -> dict:
    return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in config.items()}


def lending_enabled(config: dict) -> bool:
    return config["model_type"] == "pooled_lending"


def dec(config: dict, key: str) -> Decimal:
    return Decimal(str(config[key]))

import hashlib

from django.conf import settings
from django.db import models

from apps.common.models import AppendOnlyModel, UUIDModel


class LegalDocument(UUIDModel):
    """Versioned platform legal documents (SRS 12.4). Group savings agreements live with cycle rules."""

    class Type(models.TextChoices):
        PLATFORM_TERMS = "platform_terms", "Platform Terms and Conditions"
        PRIVACY_NOTICE = "privacy_notice", "Privacy Notice"
        COMMUNITY_GUIDELINES = "community_guidelines", "Community Guidelines"
        SUBSCRIPTION_TERMS = "subscription_terms", "Subscription and Billing Terms"

    class Status(models.TextChoices):
        DRAFT = "draft"
        PUBLISHED = "published"
        RETIRED = "retired"

    doc_type = models.CharField(max_length=40, choices=Type.choices)
    version = models.CharField(max_length=20)
    title = models.CharField(max_length=200)
    body = models.TextField()
    content_hash = models.CharField(max_length=64, editable=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    # Every user must accept (or acknowledge) the current version before using the platform.
    requires_acceptance = models.BooleanField(default=True)
    effective_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["doc_type", "version"], name="uniq_legal_doc_version")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            original = LegalDocument.objects.only("status", "body").get(pk=self.pk)
            if original.status != self.Status.DRAFT and original.body != self.body:
                raise ValueError("Published legal documents cannot be edited; publish a new version")
        self.content_hash = hashlib.sha256(self.body.encode()).hexdigest()
        super().save(*args, **kwargs)


class LegalAcceptance(AppendOnlyModel):
    """Evidence that a user accepted (or acknowledged) a specific document version (BR-041)."""

    class Method(models.TextChoices):
        ACCEPTED = "accepted"
        ACKNOWLEDGED = "acknowledged"  # privacy notices are acknowledged, not consented to

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="legal_acceptances")
    document = models.ForeignKey(LegalDocument, on_delete=models.PROTECT, related_name="acceptances")
    method = models.CharField(max_length=20, choices=Method.choices)
    context = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "document"], name="uniq_acceptance")]

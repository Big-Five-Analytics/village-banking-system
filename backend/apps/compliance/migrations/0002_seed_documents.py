"""Seed placeholder platform documents so the app works out of the box.

These texts are PLACEHOLDERS. They must be replaced by documents reviewed by a Zambian legal adviser
(SRS OD-17, OD-18) before any real member uses the platform. Publish the reviewed text as a new version;
users are then asked to accept it.
"""

import hashlib

from django.db import migrations
from django.utils import timezone

PLACEHOLDER = (
    "DRAFT FOR LEGAL REVIEW. This placeholder text is not a legal agreement.\n\n"
    "VillageCycle is a record-keeping and coordination tool for savings groups. VillageCycle does not hold, "
    "move or guarantee members' money. Payments are made outside the platform, through mobile money, bank "
    "transfer or cash, and recorded here by members and group officers."
)

DOCS = [
    ("platform_terms", "VillageCycle Terms and Conditions"),
    ("privacy_notice", "VillageCycle Privacy Notice"),
]


def seed(apps, schema_editor):
    LegalDocument = apps.get_model("compliance", "LegalDocument")
    now = timezone.now()
    for doc_type, title in DOCS:
        LegalDocument.objects.get_or_create(
            doc_type=doc_type,
            version="0.1-draft",
            defaults={
                "title": title,
                "body": PLACEHOLDER,
                "content_hash": hashlib.sha256(PLACEHOLDER.encode()).hexdigest(),
                "status": "published",
                "requires_acceptance": True,
                "effective_at": now,
                "published_at": now,
            },
        )


class Migration(migrations.Migration):
    dependencies = [("compliance", "0001_initial")]

    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]

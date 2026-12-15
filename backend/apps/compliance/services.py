from django.db.models import Max

from apps.common.exceptions import DomainError

from .models import LegalAcceptance, LegalDocument


def current_required_documents() -> list[LegalDocument]:
    """The latest published version of each document type that users must accept."""
    published = LegalDocument.objects.filter(status=LegalDocument.Status.PUBLISHED, requires_acceptance=True)
    latest = published.values("doc_type").annotate(latest=Max("published_at"))
    docs = []
    for row in latest:
        doc = published.filter(doc_type=row["doc_type"], published_at=row["latest"]).first()
        if doc:
            docs.append(doc)
    return sorted(docs, key=lambda d: d.doc_type)


def outstanding_documents(user) -> list[LegalDocument]:
    required = current_required_documents()
    accepted = set(
        LegalAcceptance.objects.filter(user=user, document__in=required).values_list("document_id", flat=True)
    )
    return [d for d in required if d.id not in accepted]


def accept_documents(user, document_ids, *, context: dict | None = None) -> list[LegalAcceptance]:
    """Record acceptance of the given current documents. Every outstanding document must be included."""
    outstanding = {d.id: d for d in outstanding_documents(user)}
    given = {str(i) for i in document_ids}
    missing = [d for d_id, d in outstanding.items() if str(d_id) not in given]
    if missing:
        raise DomainError(
            "TERMS_NOT_ACCEPTED",
            "Please accept all current legal documents",
            details={"required": [{"id": str(d.id), "type": d.doc_type, "version": d.version} for d in missing]},
        )
    created = []
    for doc in outstanding.values():
        method = (
            LegalAcceptance.Method.ACKNOWLEDGED
            if doc.doc_type == LegalDocument.Type.PRIVACY_NOTICE
            else LegalAcceptance.Method.ACCEPTED
        )
        created.append(LegalAcceptance.objects.create(user=user, document=doc, method=method, context=context or {}))
    return created

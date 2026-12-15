import json

from .models import AuditLog


def record(actor, action: str, entity, *, group=None, reason: str = "", request=None, **metadata) -> AuditLog:
    """Write an audit entry inside the caller's transaction, so it commits or rolls back with the change."""
    return AuditLog.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        group=group,
        action=action,
        entity_type=type(entity).__name__,
        entity_id=str(entity.pk),
        reason=reason[:500],
        metadata=json.loads(json.dumps(metadata, default=str)),
        request_id=getattr(request, "request_id", "") if request else "",
    )

import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import salted_hmac

from apps.common.exceptions import DomainError

from . import sms
from .models import PhoneCode, User


def _hash(phone: str, purpose: str, code: str) -> str:
    return salted_hmac("villagecycle.accounts.otp", f"{phone}:{purpose}:{code}", algorithm="sha256").hexdigest()


def issue_code(phone: str, purpose: str) -> None:
    code = f"{secrets.randbelow(1_000_000):06d}"
    with transaction.atomic():
        PhoneCode.objects.filter(phone=phone, purpose=purpose, consumed_at__isnull=True).update(consumed_at=timezone.now())
        PhoneCode.objects.create(
            phone=phone,
            purpose=purpose,
            code_hash=_hash(phone, purpose, code),
            expires_at=timezone.now() + timedelta(seconds=settings.OTP_TTL_SECONDS),
        )
    minutes = settings.OTP_TTL_SECONDS // 60
    sms.send_sms(phone, f"Your VillageCycle code is {code}. It expires in {minutes} minutes. Never share it.")


def consume_code(phone: str, purpose: str, code: str) -> None:
    """Raise unless `code` is the current, unexpired code. Each wrong guess counts toward the limit."""
    with transaction.atomic():
        record = (
            PhoneCode.objects.select_for_update()
            .filter(phone=phone, purpose=purpose, consumed_at__isnull=True)
            .order_by("-created_at")
            .first()
        )
        usable = (
            record is not None
            and record.expires_at >= timezone.now()
            and record.attempts < settings.OTP_MAX_ATTEMPTS
        )
        matched = usable and hmac.compare_digest(record.code_hash, _hash(phone, purpose, code.strip()))
        if record is not None and usable:
            record.attempts += 1
            if matched:
                record.consumed_at = timezone.now()
            record.save(update_fields=["attempts", "consumed_at"])
    # Raised after commit so a wrong guess still counts against the attempt limit.
    if not matched:
        raise DomainError("INVALID_CODE", "The code is wrong or has expired. Request a new one.")


def revoke_all_sessions(user: User) -> None:
    User.objects.filter(pk=user.pk).update(session_version=F("session_version") + 1)
    user.refresh_from_db(fields=["session_version"])
    close_live_connections(user)


def close_live_connections(user: User) -> None:
    """Open WebSockets authenticated before a session revocation are closed too, not only HTTP sessions."""
    from apps.common.realtime import publish, user_channel

    publish(user_channel(user.pk), "session.revoked", {})

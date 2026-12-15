"""SMS delivery adapter (NFR-020: providers sit behind replaceable adapters).

Real providers (e.g. a Zambian SMS gateway) are added as new backends after provider review.
"""

import logging

from django.conf import settings

log = logging.getLogger("villagecycle.sms")

# Messages sent with the "memory" backend, for tests.
outbox: list[tuple[str, str]] = []


def send_sms(phone: str, message: str) -> None:
    backend = settings.SMS_BACKEND
    if backend == "memory":
        outbox.append((phone, message))
    elif backend == "console":
        log.warning("SMS to %s: %s", phone, message)
    else:
        raise RuntimeError(f"Unknown SMS backend: {backend}")

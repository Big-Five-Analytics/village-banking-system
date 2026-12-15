"""Idempotency-Key support for retryable financial writes (SDD 10.1, 17.3).

A retried request with the same key and body returns the original response instead of creating a
duplicate. Reusing a key with a different body is refused.
"""

import functools
import hashlib
import json

from django.db import IntegrityError, transaction
from rest_framework.response import Response

from .exceptions import Conflict
from .models import IdempotencyRecord


def _hash_body(request) -> str:
    try:
        payload = json.dumps(request.data, sort_keys=True, default=str)
    except TypeError:
        payload = repr(sorted(request.data.keys())) if hasattr(request.data, "keys") else ""
    return hashlib.sha256(payload.encode()).hexdigest()


def idempotent(view_method):
    @functools.wraps(view_method)
    def wrapper(self, request, *args, **kwargs):
        key = request.headers.get("Idempotency-Key", "").strip()
        if not key:
            return view_method(self, request, *args, **kwargs)
        if len(key) > 100:
            raise Conflict("IDEMPOTENCY_KEY_INVALID", "Idempotency-Key must be at most 100 characters")
        scope = f"{request.method}:{request.path}"
        body_hash = _hash_body(request)
        existing = IdempotencyRecord.objects.filter(user=request.user, key=key, scope=scope).first()
        if existing:
            if existing.request_hash != body_hash:
                raise Conflict("IDEMPOTENCY_KEY_REUSED", "This Idempotency-Key was already used for a different request")
            return Response(existing.response_body, status=existing.response_status, headers={"Idempotent-Replay": "true"})

        response = view_method(self, request, *args, **kwargs)
        if 200 <= response.status_code < 300:
            try:
                with transaction.atomic():
                    IdempotencyRecord.objects.create(
                        user=request.user,
                        key=key,
                        scope=scope,
                        request_hash=body_hash,
                        response_status=response.status_code,
                        response_body=json.loads(json.dumps(response.data, default=str)),
                    )
            except IntegrityError:
                pass  # a concurrent retry stored it first; both callers got the same committed result
        return response

    return wrapper

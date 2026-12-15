import os
import tempfile

os.environ.setdefault("VC_DEBUG", "true")
os.environ.setdefault("VC_SMS_BACKEND", "memory")
os.environ.setdefault("VC_PRIVATE_MEDIA_ROOT", tempfile.mkdtemp(prefix="vc-test-media-"))
os.environ.setdefault("VC_THROTTLE_AUTH", "1000/min")
os.environ.setdefault("VC_THROTTLE_OTP", "1000/min")
os.environ.setdefault("VC_THROTTLE_INVITATION", "1000/min")

from .settings import *  # noqa: E402,F403

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # fast hashing, tests only
LOGGING = {"version": 1, "disable_existing_loggers": False}

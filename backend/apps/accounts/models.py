import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.utils.crypto import salted_hmac

from .phone import normalize_phone


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, phone, password, full_name, **extra):
        normalized = normalize_phone(phone)
        if not normalized:
            raise ValueError("Invalid phone number")
        user = self.model(phone=normalized, full_name=full_name, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, phone, password, full_name="Operator", **extra):
        # Django's admin site is not used; platform administration has its own role model.
        return self.create_user(phone, password, full_name, **extra)


class User(AbstractBaseUser):
    """One platform account per person (BR-001). Group roles live on memberships, not here."""

    class Status(models.TextChoices):
        ACTIVE = "active"
        SUSPENDED = "suspended"
        CLOSED = "closed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    phone = models.CharField(max_length=20, unique=True)
    full_name = models.CharField(max_length=120)
    email = models.EmailField(blank=True)
    phone_verified_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    # Bumping this invalidates every session the user has (logout everywhere, password reset).
    session_version = models.PositiveIntegerField(default=0)
    date_joined = models.DateTimeField(auto_now_add=True)

    objects = UserManager()

    USERNAME_FIELD = "phone"
    REQUIRED_FIELDS = ["full_name"]

    @property
    def is_active(self) -> bool:
        return self.status == self.Status.ACTIVE

    @property
    def phone_verified(self) -> bool:
        return self.phone_verified_at is not None

    def _get_session_auth_hash(self, secret=None):
        return salted_hmac(
            "villagecycle.accounts.session",
            f"{self.password}:{self.session_version}",
            secret=secret,
            algorithm="sha256",
        ).hexdigest()

    def __str__(self):
        return f"{self.full_name} ({self.phone})"


class PhoneCode(models.Model):
    """A one-time code sent by SMS. Only an HMAC of the code is stored."""

    class Purpose(models.TextChoices):
        VERIFY_PHONE = "verify_phone"
        RESET_PASSWORD = "reset_password"

    phone = models.CharField(max_length=20, db_index=True)
    purpose = models.CharField(max_length=20, choices=Purpose.choices)
    code_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

from django.contrib.auth import authenticate, login, logout, password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.middleware.csrf import get_token
from django.utils import timezone
from rest_framework import serializers
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import record
from apps.common.exceptions import Conflict, DomainError
from apps.compliance.services import accept_documents

from . import services
from .models import PhoneCode, User
from .phone import normalize_phone


class UserSerializer(serializers.ModelSerializer):
    phone_verified = serializers.BooleanField(read_only=True)

    class Meta:
        model = User
        fields = ["id", "full_name", "phone", "email", "phone_verified", "status", "date_joined"]
        read_only_fields = ["id", "phone", "phone_verified", "status", "date_joined"]


def _phone(value: str) -> str:
    phone = normalize_phone(value)
    if phone is None:
        raise serializers.ValidationError("Enter a valid mobile number, e.g. 0971234567 or +260971234567")
    return phone


class CsrfView(APIView):
    """The browser app calls this first to receive its CSRF cookie."""

    permission_classes = [AllowAny]

    def get(self, request):
        return Response({"csrf_token": get_token(request)})


class RegisterView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "auth"

    class Input(serializers.Serializer):
        full_name = serializers.CharField(min_length=2, max_length=120)
        phone = serializers.CharField()
        email = serializers.EmailField(required=False, allow_blank=True)
        password = serializers.CharField(write_only=True)
        accepted_document_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False)

        def validate_phone(self, value):
            return _phone(value)

        def validate(self, attrs):
            password_validation.validate_password(
                attrs["password"], User(full_name=attrs["full_name"], phone=attrs["phone"])
            )
            return attrs

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        if User.objects.filter(phone=v["phone"]).exists():
            raise Conflict("PHONE_ALREADY_REGISTERED", "An account with this phone number already exists. Log in instead.")
        with transaction.atomic():
            user = User.objects.create_user(v["phone"], v["password"], v["full_name"].strip(), email=v.get("email", ""))
            accept_documents(user, v["accepted_document_ids"], context={"at": "registration"})
            record(user, "account.registered", user, request=request)
        services.issue_code(user.phone, PhoneCode.Purpose.VERIFY_PHONE)
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        return Response(UserSerializer(user).data, status=201)


class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "auth"

    class Input(serializers.Serializer):
        phone = serializers.CharField()
        password = serializers.CharField()

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        phone = normalize_phone(data.validated_data["phone"]) or ""
        user = authenticate(request, phone=phone, password=data.validated_data["password"])
        if user is None:
            suspended = User.objects.filter(phone=phone, status=User.Status.SUSPENDED).exists()
            if suspended:
                raise DomainError("ACCOUNT_SUSPENDED", "This account is suspended. Contact VillageCycle support.", status=403)
            raise DomainError("INVALID_CREDENTIALS", "Phone number or password is incorrect", status=401)
        login(request, user)
        return Response(UserSerializer(user).data)


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        logout(request)
        return Response(status=204)


class LogoutEverywhereView(APIView):
    """Session revocation (FR-AUTH-006): ends every session on every device."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        services.revoke_all_sessions(request.user)
        record(request.user, "account.sessions_revoked", request.user, request=request)
        logout(request)
        return Response(status=204)


class SendPhoneCodeView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_scope = "otp"

    def post(self, request):
        if request.user.phone_verified:
            raise Conflict("ALREADY_VERIFIED", "Your phone number is already verified")
        services.issue_code(request.user.phone, PhoneCode.Purpose.VERIFY_PHONE)
        return Response(status=202)


class VerifyPhoneView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_scope = "auth"

    class Input(serializers.Serializer):
        code = serializers.CharField(min_length=6, max_length=6)

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        services.consume_code(request.user.phone, PhoneCode.Purpose.VERIFY_PHONE, data.validated_data["code"])
        request.user.phone_verified_at = timezone.now()
        request.user.save(update_fields=["phone_verified_at"])
        record(request.user, "account.phone_verified", request.user, request=request)
        return Response(UserSerializer(request.user).data)


class PasswordResetRequestView(APIView):
    """Always answers 202, so the endpoint cannot be used to discover registered numbers (SDD 11.2)."""

    permission_classes = [AllowAny]
    throttle_scope = "otp"

    class Input(serializers.Serializer):
        phone = serializers.CharField()

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        phone = normalize_phone(data.validated_data["phone"])
        if phone and User.objects.filter(phone=phone, status=User.Status.ACTIVE).exists():
            services.issue_code(phone, PhoneCode.Purpose.RESET_PASSWORD)
        return Response(status=202)


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = "auth"

    class Input(serializers.Serializer):
        phone = serializers.CharField()
        code = serializers.CharField(min_length=6, max_length=6)
        new_password = serializers.CharField()

    def post(self, request):
        data = self.Input(data=request.data)
        data.is_valid(raise_exception=True)
        phone = normalize_phone(data.validated_data["phone"]) or ""
        services.consume_code(phone, PhoneCode.Purpose.RESET_PASSWORD, data.validated_data["code"])
        user = User.objects.filter(phone=phone).first()
        if user is None:
            raise DomainError("INVALID_CODE", "The code is wrong or has expired. Request a new one.")
        try:
            password_validation.validate_password(data.validated_data["new_password"], user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": exc.messages})
        with transaction.atomic():
            user.set_password(data.validated_data["new_password"])
            user.session_version += 1  # sign out every existing session
            user.save(update_fields=["password", "session_version"])
            record(user, "account.password_reset", user, request=request)
            services.close_live_connections(user)
        return Response(status=204)


class MeView(APIView):
    # Reachable before accepting updated terms, so the app can show what needs accepting.
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)

    def patch(self, request):
        data = UserSerializer(request.user, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.save()
        record(request.user, "account.profile_updated", request.user, request=request, fields=sorted(request.data))
        return Response(data.data)

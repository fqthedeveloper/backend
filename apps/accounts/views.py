from datetime import timedelta
from pathlib import Path
import uuid

from django.conf import settings
from django.utils import timezone
from rest_framework import generics, permissions, serializers, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from apps.audit.models import AuditLog
from apps.audit.services import get_client_ip, log_audit

from .models import (
    OTPChallenge,
    Permission,
    Role,
    User,
    UserDeptScope,
    UserPermissionOverride,
    UserRole,
    UserSession,
    normalize_indian_mobile,
)
from .otp_service import OTPCooldownError, OTPDeliveryError, create_otp_group, verify_otp_group
from .permissions import HasRBACPermission


def _issue_staff_tokens(user: User, request, device_label: str = ""):
    refresh = RefreshToken.for_user(user)
    jti = str(refresh["jti"])
    refresh["realm"] = "staff"
    refresh["email"] = user.email
    refresh["roles"] = list(user.get_active_roles().values_list("code", flat=True))
    access = refresh.access_token
    access["realm"] = "staff"
    access["email"] = user.email
    access["roles"] = refresh["roles"]
    access["session_jti"] = jti

    UserSession.objects.create(
        user=user,
        refresh_jti=jti,
        device_label=device_label[:160],
        ip_address=get_client_ip(request),
        expires_at=timezone.now() + settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"],
    )
    user.last_login = timezone.now()
    user.failed_login_count = 0
    user.locked_until = None
    user.save(update_fields=["last_login", "failed_login_count", "locked_until", "updated_at"])

    return {
        "access": str(access),
        "refresh": str(refresh),
        "user": StaffUserProfileSerializer(user).data,
    }


def _find_staff_user(email: str, mobile: str) -> User | None:
    norm_email = (email or "").strip().lower()
    norm_mobile = ""
    if mobile:
        try:
            norm_mobile = normalize_indian_mobile(mobile)
        except Exception:
            return None

    if settings.AUTH_REQUIRE_BOTH_IDENTIFIERS:
        if not norm_email or not norm_mobile:
            return None
        return User.objects.filter(email=norm_email, mobile=norm_mobile, is_active=True).first()

    if norm_email and norm_mobile:
        return User.objects.filter(email=norm_email, mobile=norm_mobile, is_active=True).first()
    if norm_email:
        return User.objects.filter(email=norm_email, is_active=True).first()
    if norm_mobile:
        return User.objects.filter(mobile=norm_mobile, is_active=True).first()
    return None


def _record_failed_login(user: User | None, request, reason: str):
    if user:
        user.failed_login_count += 1
        if user.failed_login_count >= settings.AUTH_LOCKOUT_MAX_FAILURES:
            user.locked_until = timezone.now() + timedelta(minutes=settings.AUTH_LOCKOUT_MINUTES)
        user.save(update_fields=["failed_login_count", "locked_until", "updated_at"])
    log_audit(
        action=AuditLog.Action.LOGIN_FAILED,
        module="accounts",
        request=request,
        actor_user=user,
        after_state={"reason": reason},
    )


def _create_password_login_mfa_choice_response():
    return Response(
        {
            "mfa_choice_required": True,
            "channels": ["email", "sms"],
            "detail": "Choose Email or SMS to receive an OTP and verify your account.",
        },
        status=status.HTTP_200_OK,
    )


class StaffUserProfileSerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField()
    effective_permissions = serializers.SerializerMethodField()
    dept_scopes = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "mobile",
            "full_name",
            "profile_photo_url",
            "account_type",
            "is_email_verified",
            "is_mobile_verified",
            "mfa_enabled",
            "otp_delivery_policy",
            "roles",
            "effective_permissions",
            "dept_scopes",
        ]

    def get_roles(self, obj):
        return list(obj.get_active_roles().values("code", "name", "hierarchy_level"))

    def get_effective_permissions(self, obj):
        return obj.get_effective_permissions()

    def get_dept_scopes(self, obj):
        return list(obj.dept_scopes.values("department_slug", "can_view", "can_manage"))


class PasswordLoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    mobile = serializers.CharField(max_length=20)
    password = serializers.CharField(write_only=True)


class OTPRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()
    mobile = serializers.CharField(max_length=20)
    channel = serializers.ChoiceField(choices=["EMAIL", "SMS"], default="EMAIL")


class OTPVerifySerializer(serializers.Serializer):
    challenge_group_id = serializers.UUIDField()
    email_otp = serializers.CharField(max_length=6, required=False, allow_blank=True)
    mobile_otp = serializers.CharField(max_length=6, required=False, allow_blank=True)


class PasswordResetSerializer(OTPVerifySerializer):
    new_password = serializers.CharField(min_length=8, write_only=True)


class StaffPasswordLoginView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_login"

    def post(self, request):
        ser = PasswordLoginSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = _find_staff_user(ser.validated_data["email"], ser.validated_data["mobile"])
        if not user:
            _record_failed_login(user, request, "Invalid credentials or account locked")
            return Response(
                {"detail": "Invalid email, mobile number, or password."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if user.is_locked():
            if not user.check_password(ser.validated_data["password"]):
                _record_failed_login(user, request, "Account locked; invalid password")
            return _create_password_login_mfa_choice_response()

        if not user.check_password(ser.validated_data["password"]):
            _record_failed_login(user, request, "Invalid credentials or account locked")
            user.refresh_from_db(fields=["failed_login_count", "locked_until"])
            if user.failed_login_count >= settings.AUTH_LOCKOUT_MAX_FAILURES:
                return _create_password_login_mfa_choice_response()
            return Response(
                {
                    "detail": (
                        f"Incorrect password. "
                        f"{settings.AUTH_LOCKOUT_MAX_FAILURES - user.failed_login_count} attempt(s) remaining."
                    )
                },
                status=status.HTTP_401_UNAUTHORIZED,
            )

        tokens = _issue_staff_tokens(user, request, request.META.get("HTTP_USER_AGENT", ""))
        log_audit(action=AuditLog.Action.LOGIN, module="accounts", request=request, actor_user=user)
        return Response(tokens, status=status.HTTP_200_OK)


class StaffOTPRequestView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp_request"

    def post(self, request):
        ser = OTPRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = _find_staff_user(ser.validated_data["email"], ser.validated_data["mobile"])
        if not user:
            # Anti-enumeration generic response
            return Response(
                {"detail": "If account details match an active account, OTP code(s) have been dispatched."},
                status=status.HTTP_200_OK,
            )
        channel_mode = ser.validated_data["channel"]
        try:
            group_id, dev_codes = create_otp_group(
                realm=OTPChallenge.Realm.STAFF,
                email=user.email,
                mobile=user.mobile,
                purpose=OTPChallenge.Purpose.LOGIN,
                channel_mode=channel_mode,
            )
        except OTPCooldownError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        except OTPDeliveryError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        log_audit(
            action=AuditLog.Action.OTP_REQUEST,
            module="accounts",
            request=request,
            actor_user=user,
            after_state={"purpose": "LOGIN", "channel": channel_mode},
        )
        payload = {
            "challenge_group_id": str(group_id),
            "channels": (
                ["email", "sms"]
                if channel_mode == "BOTH"
                else [channel_mode.lower()]
            ),
            "detail": "If account details match an active account, OTP code(s) have been dispatched.",
        }
        if dev_codes:
            payload["dev_otp_codes"] = dev_codes
        return Response(payload, status=status.HTTP_200_OK)


class StaffOTPVerifyView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        ser = OTPVerifySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        ok, err, targets = verify_otp_group(
            challenge_group_id=ser.validated_data["challenge_group_id"],
            realm=OTPChallenge.Realm.STAFF,
            email_otp=ser.validated_data.get("email_otp", ""),
            mobile_otp=ser.validated_data.get("mobile_otp", ""),
        )
        if not ok:
            return Response({"detail": err}, status=status.HTTP_400_BAD_REQUEST)

        user = None
        if "email" in targets:
            user = User.objects.filter(email=targets["email"], is_active=True).first()
        elif "sms" in targets:
            user = User.objects.filter(mobile=targets["sms"], is_active=True).first()
        if not user:
            return Response({"detail": "Account not found."}, status=status.HTTP_404_NOT_FOUND)

        changed = []
        if "email" in targets and not user.is_email_verified:
            user.is_email_verified = True
            changed.append("is_email_verified")
        if "sms" in targets and not user.is_mobile_verified:
            user.is_mobile_verified = True
            changed.append("is_mobile_verified")
        if user.failed_login_count:
            user.failed_login_count = 0
            changed.append("failed_login_count")
        if user.locked_until:
            user.locked_until = None
            changed.append("locked_until")
        if changed:
            user.save(update_fields=[*changed, "updated_at"])

        tokens = _issue_staff_tokens(user, request, request.META.get("HTTP_USER_AGENT", ""))
        log_audit(action=AuditLog.Action.OTP_VERIFY, module="accounts", request=request, actor_user=user)
        return Response(tokens, status=status.HTTP_200_OK)


class StaffPasswordResetView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        ser = PasswordResetSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        ok, err, targets = verify_otp_group(
            challenge_group_id=ser.validated_data["challenge_group_id"],
            realm=OTPChallenge.Realm.STAFF,
            email_otp=ser.validated_data.get("email_otp", ""),
            mobile_otp=ser.validated_data.get("mobile_otp", ""),
        )
        if not ok:
            return Response({"detail": err}, status=status.HTTP_400_BAD_REQUEST)

        user = (
            User.objects.filter(email=targets["email"], is_active=True).first()
            if "email" in targets
            else User.objects.filter(mobile=targets.get("sms", ""), is_active=True).first()
        )
        if not user:
            return Response({"detail": "Account not found."}, status=status.HTTP_404_NOT_FOUND)

        user.set_password(ser.validated_data["new_password"])
        user.last_password_change = timezone.now()
        user.failed_login_count = 0
        user.locked_until = None
        user.save(update_fields=["password", "last_password_change", "failed_login_count", "locked_until", "updated_at"])
        UserSession.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=timezone.now())
        log_audit(action=AuditLog.Action.PASSWORD_RESET, module="accounts", request=request, actor_user=user)
        return Response({"detail": "Password reset successful. Please sign in again."})


class StaffMeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(StaffUserProfileSerializer(request.user).data)

    def patch(self, request):
        full_name = request.data.get("full_name")
        profile_photo_url = request.data.get("profile_photo_url")
        current_password = request.data.get("current_password")
        new_password = request.data.get("new_password")

        if full_name is not None:
            full_name = str(full_name).strip()
            if len(full_name) < 2:
                return Response({"detail": "Full name must contain at least 2 characters."}, status=status.HTTP_400_BAD_REQUEST)
            request.user.full_name = full_name

        if profile_photo_url is not None:
            url = str(profile_photo_url).strip()
            low = url.lower()
            if url and not (low.startswith("http://") or low.startswith("https://") or url.startswith("/")):
                return Response({"detail": "Profile photo URL is invalid."}, status=status.HTTP_400_BAD_REQUEST)
            request.user.profile_photo_url = url

        if current_password or new_password:
            if not current_password or not new_password:
                return Response({"detail": "Current password and new password are required."}, status=status.HTTP_400_BAD_REQUEST)
            if not request.user.check_password(current_password):
                return Response({"detail": "Current password is incorrect."}, status=status.HTTP_400_BAD_REQUEST)
            if len(new_password) < 8:
                return Response({"detail": "New password must contain at least 8 characters."}, status=status.HTTP_400_BAD_REQUEST)
            request.user.set_password(new_password)
            request.user.last_password_change = timezone.now()
            UserSession.objects.filter(user=request.user, revoked_at__isnull=True).update(revoked_at=timezone.now())

        request.user.save()
        return Response(StaffUserProfileSerializer(request.user).data)


class StaffProfilePhotoUploadView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        from PIL import Image, UnidentifiedImageError

        file_obj = request.FILES.get("file")
        if not file_obj:
            return Response({"detail": "No file uploaded."}, status=status.HTTP_400_BAD_REQUEST)
        ext = Path(file_obj.name).suffix.lower()
        if ext not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
            return Response({"detail": "Only PNG, JPG, JPEG, WEBP, or GIF images are allowed."}, status=status.HTTP_400_BAD_REQUEST)
        if file_obj.size > 5 * 1024 * 1024:
            return Response({"detail": "Image file must be 5 MB or smaller."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            file_obj.seek(0)
            with Image.open(file_obj) as img:
                img.verify()
            file_obj.seek(0)
        except (UnidentifiedImageError, OSError, SyntaxError):
            return Response({"detail": "Uploaded file is not a valid image."}, status=status.HTTP_400_BAD_REQUEST)

        upload_dir = Path(settings.MEDIA_ROOT) / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{uuid.uuid4().hex}{ext}"
        with open(upload_dir / filename, "wb") as dest:
            for chunk in file_obj.chunks():
                dest.write(chunk)
        return Response({"url": f"{settings.MEDIA_URL}uploads/{filename}"}, status=status.HTTP_201_CREATED)


class StaffProfileIdentityRequestSerializer(serializers.Serializer):
    email = serializers.EmailField(required=False)
    mobile = serializers.CharField(max_length=20, required=False)


class StaffProfileIdentityRequestView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp_request"

    def post(self, request):
        ser = StaffProfileIdentityRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        email = ser.validated_data.get("email", "").strip().lower()
        mobile = ser.validated_data.get("mobile", "")
        if not email and not mobile:
            return Response({"detail": "Enter a new email or mobile number."}, status=status.HTTP_400_BAD_REQUEST)

        if email:
            email = email
            if User.objects.exclude(pk=request.user.pk).filter(email=email).exists():
                return Response({"detail": "This email is already used by another account."}, status=status.HTTP_400_BAD_REQUEST)
        if mobile:
            try:
                mobile = normalize_indian_mobile(mobile)
            except Exception as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            if User.objects.exclude(pk=request.user.pk).filter(mobile=mobile).exists():
                return Response({"detail": "This mobile number is already used by another account."}, status=status.HTTP_400_BAD_REQUEST)

        channel_mode = "EMAIL" if email and not mobile else "SMS" if mobile and not email else "BOTH"
        try:
            group_id, dev_codes = create_otp_group(
                realm=OTPChallenge.Realm.STAFF,
                email=email or request.user.email,
                mobile=mobile or request.user.mobile,
                purpose=OTPChallenge.Purpose.VERIFY_PROFILE,
                channel_mode=channel_mode,
                enforce_cooldown=False,
            )
        except OTPCooldownError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        except OTPDeliveryError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        payload = {
            "challenge_group_id": str(group_id),
            "channels": ["email"] if channel_mode == "EMAIL" else ["sms"] if channel_mode == "SMS" else ["email", "sms"],
            "detail": "Verification OTP dispatched to the new email/mobile.",
        }
        if dev_codes:
            payload["dev_otp_codes"] = dev_codes
        return Response(payload, status=status.HTTP_200_OK)


class StaffProfileIdentityVerifyView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        ser = OTPVerifySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        ok, err, targets = verify_otp_group(
            challenge_group_id=ser.validated_data["challenge_group_id"],
            realm=OTPChallenge.Realm.STAFF,
            email_otp=ser.validated_data.get("email_otp", ""),
            mobile_otp=ser.validated_data.get("mobile_otp", ""),
        )
        if not ok:
            return Response({"detail": err}, status=status.HTTP_400_BAD_REQUEST)

        if "email" in targets:
            new_email = targets["email"]
            if User.objects.exclude(pk=request.user.pk).filter(email=new_email).exists():
                return Response({"detail": "This email is already used by another account."}, status=status.HTTP_400_BAD_REQUEST)
            request.user.email = new_email
            request.user.is_email_verified = True
        if "sms" in targets:
            new_mobile = targets["sms"]
            if User.objects.exclude(pk=request.user.pk).filter(mobile=new_mobile).exists():
                return Response({"detail": "This mobile number is already used by another account."}, status=status.HTTP_400_BAD_REQUEST)
            request.user.mobile = new_mobile
            request.user.is_mobile_verified = True
        request.user.save()
        log_audit(
            action=AuditLog.Action.OTP_VERIFY,
            module="accounts",
            request=request,
            actor_user=request.user,
            after_state={"purpose": "VERIFY_PROFILE"},
        )
        return Response(StaffUserProfileSerializer(request.user).data)


class RoleSerializer(serializers.ModelSerializer):
    permission_codes = serializers.SerializerMethodField()

    class Meta:
        model = Role
        fields = ["id", "code", "name", "description", "hierarchy_level", "is_system_role", "permission_codes"]

    def get_permission_codes(self, obj):
        return list(obj.role_permissions.select_related("permission").values("permission__code", "scope"))


class RoleListView(generics.ListAPIView):
    queryset = Role.objects.filter(is_active=True)
    serializer_class = RoleSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "users.view"
    pagination_class = None


class PermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Permission
        fields = ["id", "code", "module", "action", "description"]


class PermissionListView(generics.ListAPIView):
    queryset = Permission.objects.all()
    serializer_class = PermissionSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "users.view"
    pagination_class = None


class StaffTokenRefreshView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        raw_refresh = request.data.get("refresh")
        if not raw_refresh:
            return Response({"detail": "Refresh token required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            refresh = RefreshToken(raw_refresh)
            if refresh.get("realm") not in (None, "staff"):
                return Response({"detail": "Invalid token realm."}, status=status.HTTP_401_UNAUTHORIZED)
            jti = str(refresh.get("jti", ""))
            session = UserSession.objects.filter(
                refresh_jti=jti,
                revoked_at__isnull=True,
                expires_at__gt=timezone.now(),
            ).first()
            if not session:
                return Response({"detail": "Session revoked or expired."}, status=status.HTTP_401_UNAUTHORIZED)
            user = User.objects.filter(id=refresh["user_id"], is_active=True).first()
            if not user:
                return Response({"detail": "Account inactive."}, status=status.HTTP_401_UNAUTHORIZED)
            access = refresh.access_token
            access["realm"] = "staff"
            access["email"] = user.email
            access["roles"] = list(user.get_active_roles().values_list("code", flat=True))
            access["session_jti"] = jti
            return Response({"access": str(access)})
        except Exception:
            return Response({"detail": "Invalid or expired refresh token."}, status=status.HTTP_401_UNAUTHORIZED)


class StaffLogoutView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        raw_refresh = request.data.get("refresh")
        if raw_refresh:
            try:
                jti = str(RefreshToken(raw_refresh).get("jti", ""))
                UserSession.objects.filter(user=request.user, refresh_jti=jti, revoked_at__isnull=True).update(
                    revoked_at=timezone.now()
                )
            except Exception:
                pass
        log_audit(action=AuditLog.Action.LOGOUT, module="accounts", request=request, actor_user=request.user)
        return Response({"detail": "Signed out successfully."})


class StaffPasswordResetRequestView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp_request"

    def post(self, request):
        ser = OTPRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        user = _find_staff_user(ser.validated_data["email"], ser.validated_data["mobile"])
        if not user or user.is_locked():
            return Response(
                {"detail": "If account details match an active account, reset OTP code(s) have been dispatched."},
                status=status.HTTP_200_OK,
            )
        channel_mode = ser.validated_data["channel"]
        try:
            group_id, dev_codes = create_otp_group(
                realm=OTPChallenge.Realm.STAFF,
                email=user.email,
                mobile=user.mobile,
                purpose=OTPChallenge.Purpose.RESET,
                channel_mode=channel_mode,
            )
        except OTPCooldownError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        except OTPDeliveryError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        log_audit(
            action=AuditLog.Action.OTP_REQUEST,
            module="accounts",
            request=request,
            actor_user=user,
            after_state={"purpose": "RESET", "channel": channel_mode},
        )
        payload = {
            "challenge_group_id": str(group_id),
            "channels": (
                ["email", "sms"]
                if channel_mode == "BOTH"
                else [channel_mode.lower()]
            ),
            "detail": "If account details match an active account, reset OTP code(s) have been dispatched.",
        }
        if dev_codes:
            payload["dev_otp_codes"] = dev_codes
        return Response(payload, status=status.HTTP_200_OK)


class StaffUserAdminSerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField()
    role_codes = serializers.ListField(child=serializers.CharField(), write_only=True, required=False)
    password = serializers.CharField(write_only=True, required=False, min_length=8)

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "mobile",
            "full_name",
            "account_type",
            "is_active",
            "account_status_reason",
            "account_status_changed_at",
            "is_email_verified",
            "is_mobile_verified",
            "mfa_enabled",
            "otp_delivery_policy",
            "last_login",
            "created_at",
            "roles",
            "role_codes",
            "password",
        ]
        read_only_fields = ["id", "last_login", "created_at", "account_status_changed_at"]

    def get_roles(self, obj):
        return list(obj.get_active_roles().values("code", "name"))

    def create(self, validated_data):
        actor = self.context["request"].user
        role_codes = validated_data.pop("role_codes", [])
        if "SUPER_ADMIN" in role_codes and not actor.is_superuser:
            raise PermissionDenied("Only a Superuser can assign the SUPER_ADMIN role.")
        password = validated_data.pop("password", None)
        user = User.objects.create_user(password=password, **validated_data)
        for idx, code in enumerate(role_codes):
            role = Role.objects.filter(code=code, is_active=True).first()
            if role:
                UserRole.objects.update_or_create(
                    user=user,
                    role=role,
                    defaults={"is_primary": idx == 0, "assigned_by": actor},
                )
        return user

    def update(self, instance, validated_data):
        actor = self.context["request"].user
        if instance.is_superuser and not actor.is_superuser:
            raise PermissionDenied("Only a Superuser can modify a Superuser account.")
        role_codes = validated_data.pop("role_codes", None)
        if role_codes is not None and "SUPER_ADMIN" in role_codes and not actor.is_superuser:
            raise PermissionDenied("Only a Superuser can assign the SUPER_ADMIN role.")
        password = validated_data.pop("password", None)
        status_reason = validated_data.pop("account_status_reason", None)
        if "is_active" in validated_data:
            if validated_data["is_active"] is False and not status_reason:
                raise serializers.ValidationError({"account_status_reason": "A reason is required to disable a staff account."})
            if validated_data["is_active"] is True:
                instance.account_status_reason = ""
            elif status_reason is not None:
                instance.account_status_reason = str(status_reason).strip()
            instance.account_status_changed_at = timezone.now()
            if not validated_data["is_active"]:
                UserSession.objects.filter(user=instance, revoked_at__isnull=True).update(revoked_at=timezone.now())
        if "mobile" in validated_data:
            validated_data["mobile"] = normalize_indian_mobile(validated_data["mobile"])
        for attr, val in validated_data.items():
            setattr(instance, attr, val)
        if password:
            instance.set_password(password)
            instance.last_password_change = timezone.now()
            UserSession.objects.filter(user=instance, revoked_at__isnull=True).update(revoked_at=timezone.now())
        instance.save()
        if role_codes is not None:
            UserRole.objects.filter(user=instance).delete()
            for idx, code in enumerate(role_codes):
                role = Role.objects.filter(code=code, is_active=True).first()
                if role:
                    UserRole.objects.create(
                        user=instance,
                        role=role,
                        is_primary=idx == 0,
                        assigned_by=actor,
                    )
        return instance


class StaffUserListCreateView(generics.ListCreateAPIView):
    queryset = User.objects.all()
    serializer_class = StaffUserAdminSerializer
    permission_classes = [HasRBACPermission]
    pagination_class = None

    def get_permissions(self):
        self.required_permission = "users.manage" if self.request.method == "POST" else "users.view"
        return super().get_permissions()

    def perform_create(self, serializer):
        user = serializer.save()
        log_audit(
            action=AuditLog.Action.CREATE,
            module="accounts",
            request=self.request,
            entity_type="User",
            entity_id=str(user.pk),
            after_state={"email": user.email},
        )


class StaffUserDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = User.objects.all()
    serializer_class = StaffUserAdminSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "users.manage"

    def perform_update(self, serializer):
        user = serializer.save()
        log_audit(
            action=AuditLog.Action.UPDATE,
            module="accounts",
            request=self.request,
            entity_type="User",
            entity_id=str(user.pk),
            after_state={"email": user.email, "is_active": user.is_active},
        )

    def perform_destroy(self, instance):
        if instance.pk == self.request.user.pk:
            raise PermissionDenied("You cannot delete your own account.")
        if instance.is_superuser:
            raise PermissionDenied("Only a Superuser account can be managed through protected account operations.")
        reason = str(self.request.data.get("reason", "")).strip()
        if len(reason) < 5:
            raise serializers.ValidationError({"reason": "A deletion reason of at least 5 characters is required."})
        eid = str(instance.pk)
        email = instance.email
        instance.delete()
        log_audit(
            action=AuditLog.Action.DELETE,
            module="accounts",
            request=self.request,
            entity_type="User",
            entity_id=eid,
            after_state={"email": email, "reason": reason},
        )

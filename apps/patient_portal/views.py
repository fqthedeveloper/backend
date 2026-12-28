from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework import exceptions, permissions, serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import OTPChallenge, normalize_indian_mobile
from apps.accounts.otp_service import OTPCooldownError, OTPDeliveryError, create_otp_group, verify_otp_group
from apps.audit.models import AuditLog
from apps.audit.services import get_client_ip, log_audit
from apps.core.models import ConsentRecord

from .models import PatientAccount, PatientHIMSLink


class PatientJWTAuthentication(JWTAuthentication):
    """Strictly accepts ONLY 'patient' realm JWT tokens."""

    def get_user(self, validated_token):
        if validated_token.get("realm") != "patient":
            raise exceptions.AuthenticationFailed("Patient realm token required.")
        try:
            return PatientAccount.objects.get(id=validated_token["user_id"], is_active=True)
        except (KeyError, PatientAccount.DoesNotExist):
            raise exceptions.AuthenticationFailed("Patient account not found or inactive.")


def _issue_patient_tokens(patient: PatientAccount):
    refresh = RefreshToken()
    refresh["user_id"] = str(patient.id)
    refresh["realm"] = "patient"
    refresh["email"] = patient.email
    access = refresh.access_token
    access["user_id"] = str(patient.id)
    access["realm"] = "patient"
    access["email"] = patient.email
    patient.last_login_at = timezone.now()
    patient.failed_login_count = 0
    patient.locked_until = None
    patient.save(update_fields=["last_login_at", "failed_login_count", "locked_until", "updated_at"])
    return {
        "access": str(access),
        "refresh": str(refresh),
        "patient": PatientProfileSerializer(patient).data,
    }


def _find_patient(email: str, mobile: str) -> PatientAccount | None:
    norm_email = (email or "").strip().lower()
    try:
        norm_mobile = normalize_indian_mobile(mobile) if mobile else ""
    except Exception:
        return None
    if not norm_email or not norm_mobile:
        return None
    return PatientAccount.objects.filter(email=norm_email, mobile=norm_mobile, is_active=True).first()


class PatientProfileSerializer(serializers.ModelSerializer):
    hims_links = serializers.SerializerMethodField()

    class Meta:
        model = PatientAccount
        fields = [
            "id",
            "full_name",
            "email",
            "mobile",
            "date_of_birth",
            "gender",
            "is_email_verified",
            "is_mobile_verified",
            "last_login_at",
            "hims_links",
        ]

    def get_hims_links(self, obj):
        return list(obj.hims_links.values("id", "hims_uhid", "verification_status", "verified_at"))


class PatientRegisterSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    mobile = serializers.CharField(max_length=20)
    date_of_birth = serializers.DateField(required=False, allow_null=True)
    gender = serializers.CharField(max_length=20, required=False, allow_blank=True)
    password = serializers.CharField(min_length=8, write_only=True)
    consent_granted = serializers.BooleanField()

    def validate_consent_granted(self, value):
        if not value:
            raise serializers.ValidationError("Privacy consent is required to register.")
        return value


class PatientPasswordLoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    mobile = serializers.CharField(max_length=20)
    password = serializers.CharField(write_only=True)


class PatientOTPRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()
    mobile = serializers.CharField(max_length=20)
    channel = serializers.ChoiceField(choices=["EMAIL", "SMS", "BOTH"], default="BOTH")


class PatientOTPVerifySerializer(serializers.Serializer):
    challenge_group_id = serializers.UUIDField()
    email_otp = serializers.CharField(max_length=6, required=False, allow_blank=True)
    mobile_otp = serializers.CharField(max_length=6, required=False, allow_blank=True)


@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def portal_status(request):
    return Response(
        {
            "module": "Patient Portal (Phase 5)",
            "hims_connected": False,
            "detail": (
                "Patient Portal architecture is live with isolated accounts and dual Email+Mobile auth. "
                "Live laboratory reports, radiology reports, prescriptions, discharge summaries, and billing "
                "activate once hospital HIMS API credentials are connected. Zero dummy patient records are returned."
            ),
        },
        status=status.HTTP_200_OK,
    )


class PatientRegisterView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "public_form"

    def post(self, request):
        ser = PatientRegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        email = ser.validated_data["email"].strip().lower()
        try:
            mobile = normalize_indian_mobile(ser.validated_data["mobile"])
        except Exception as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        if PatientAccount.objects.filter(email=email).exists():
            return Response({"detail": "An account with this email already exists."}, status=status.HTTP_400_BAD_REQUEST)
        if PatientAccount.objects.filter(mobile=mobile).exists():
            return Response({"detail": "An account with this mobile number already exists."}, status=status.HTTP_400_BAD_REQUEST)

        patient = PatientAccount(
            full_name=ser.validated_data["full_name"].strip(),
            email=email,
            mobile=mobile,
            date_of_birth=ser.validated_data.get("date_of_birth"),
            gender=ser.validated_data.get("gender", ""),
        )
        patient.set_password(ser.validated_data["password"])
        patient.save()

        ConsentRecord.objects.create(
            subject_ref=str(patient.id),
            consent_type=ConsentRecord.ConsentType.PORTAL,
            granted=True,
            ip_address=get_client_ip(request),
            user_agent=(request.META.get("HTTP_USER_AGENT") or "")[:300],
        )
        log_audit(action=AuditLog.Action.CREATE, module="patient_portal", request=request, actor_patient_id=patient.id)
        return Response(_issue_patient_tokens(patient), status=status.HTTP_201_CREATED)


class PatientPasswordLoginView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_login"

    def post(self, request):
        ser = PatientPasswordLoginSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        patient = _find_patient(ser.validated_data["email"], ser.validated_data["mobile"])
        if not patient or (patient.locked_until and patient.locked_until > timezone.now()) or not patient.check_password(ser.validated_data["password"]):
            if patient:
                patient.failed_login_count += 1
                if patient.failed_login_count >= settings.AUTH_LOCKOUT_MAX_FAILURES:
                    patient.locked_until = timezone.now() + timedelta(minutes=settings.AUTH_LOCKOUT_MINUTES)
                patient.save(update_fields=["failed_login_count", "locked_until", "updated_at"])
            return Response({"detail": "Invalid email, mobile number, or password."}, status=status.HTTP_401_UNAUTHORIZED)

        log_audit(action=AuditLog.Action.LOGIN, module="patient_portal", request=request, actor_patient_id=patient.id)
        return Response(_issue_patient_tokens(patient))


class PatientOTPRequestView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "otp_request"

    def post(self, request):
        ser = PatientOTPRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        patient = _find_patient(ser.validated_data["email"], ser.validated_data["mobile"])
        if not patient:
            return Response(
                {"detail": "If details match a registered patient account, OTP code(s) have been dispatched."}
            )
        try:
            group_id, dev_codes = create_otp_group(
                realm=OTPChallenge.Realm.PATIENT,
                email=patient.email,
                mobile=patient.mobile,
                purpose=OTPChallenge.Purpose.LOGIN,
                channel_mode=ser.validated_data["channel"],
            )
        except OTPCooldownError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        except OTPDeliveryError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        payload = {
            "challenge_group_id": str(group_id),
            "channels": ["email", "sms"] if ser.validated_data["channel"] == "BOTH" else [ser.validated_data["channel"].lower()],
            "detail": "If details match a registered patient account, OTP code(s) have been dispatched.",
        }
        if dev_codes:
            payload["dev_otp_codes"] = dev_codes
        return Response(payload)


class PatientOTPVerifyView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        ser = PatientOTPVerifySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        ok, err, targets = verify_otp_group(
            challenge_group_id=ser.validated_data["challenge_group_id"],
            realm=OTPChallenge.Realm.PATIENT,
            email_otp=ser.validated_data.get("email_otp", ""),
            mobile_otp=ser.validated_data.get("mobile_otp", ""),
        )
        if not ok:
            return Response({"detail": err}, status=status.HTTP_400_BAD_REQUEST)
        patient = (
            PatientAccount.objects.filter(email=targets["email"], is_active=True).first()
            if "email" in targets
            else PatientAccount.objects.filter(mobile=targets.get("sms", ""), is_active=True).first()
        )
        if not patient:
            return Response({"detail": "Patient account not found."}, status=status.HTTP_404_NOT_FOUND)
        if "email" in targets:
            patient.is_email_verified = True
        if "sms" in targets:
            patient.is_mobile_verified = True
        patient.save(update_fields=["is_email_verified", "is_mobile_verified", "updated_at"])
        return Response(_issue_patient_tokens(patient))


class PatientMeView(APIView):
    authentication_classes = [PatientJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(PatientProfileSerializer(request.user).data)

    def patch(self, request):
        allowed = {"full_name", "date_of_birth", "gender"}
        patient: PatientAccount = request.user
        for key in allowed:
            if key in request.data:
                setattr(patient, key, request.data[key] or (None if key == "date_of_birth" else ""))
        patient.save()
        return Response(PatientProfileSerializer(patient).data)


class PatientHIMSLinkRequestView(APIView):
    authentication_classes = [PatientJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        uhid = (request.data.get("hims_uhid") or "").strip().upper()
        if not uhid:
            return Response({"detail": "Enter a valid Hospital Patient ID / UHID."}, status=status.HTTP_400_BAD_REQUEST)
        if PatientHIMSLink.objects.filter(hims_uhid=uhid).exists():
            return Response({"detail": "This UHID is already submitted for verification."}, status=status.HTTP_400_BAD_REQUEST)
        link = PatientHIMSLink.objects.create(
            patient_account=request.user,
            hims_uhid=uhid,
            verification_status=PatientHIMSLink.Status.PENDING,
        )
        return Response(
            {
                "id": str(link.id),
                "hims_uhid": link.hims_uhid,
                "verification_status": link.verification_status,
                "detail": "UHID link request submitted. Hospital management must verify your identity before enabling clinical records.",
            },
            status=status.HTTP_201_CREATED,
        )

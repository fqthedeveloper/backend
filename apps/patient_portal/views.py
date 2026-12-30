from datetime import timedelta
import secrets
import string

from django.conf import settings
from django.core.mail import send_mail
from django.db import models, transaction
from django.utils import timezone
from rest_framework import exceptions, generics, permissions, serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import OTPChallenge, normalize_indian_mobile
from apps.accounts.permissions import HasRBACPermission
from apps.hospital.serializers import AppointmentPublicSummarySerializer
from apps.hospital.models import Appointment
from apps.accounts.otp_service import OTPCooldownError, OTPDeliveryError, create_otp_group, verify_otp_group
from apps.audit.models import AuditLog
from apps.audit.services import get_client_ip, log_audit
from apps.core.models import ConsentRecord

from .models import PatientAccount, PatientDischargeRecord, PatientHIMSLink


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


def _create_patient_login_mfa_response(patient: PatientAccount, request):
    try:
        group_id, dev_codes = create_otp_group(
            realm=OTPChallenge.Realm.PATIENT,
            email=patient.email,
            mobile=patient.mobile,
            purpose=OTPChallenge.Purpose.DUAL_MFA,
            channel_mode="BOTH",
        )
    except OTPCooldownError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
    except OTPDeliveryError as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    log_audit(
        action=AuditLog.Action.OTP_REQUEST,
        module="patient_portal",
        request=request,
        actor_patient_id=patient.id,
        after_state={"purpose": "DUAL_MFA", "channel_mode": "BOTH"},
    )
    payload = {
        "mfa_required": True,
        "challenge_group_id": str(group_id),
        "channels": ["email", "sms"],
        "detail": "Verification code(s) sent. Complete OTP step to finish sign-in.",
    }
    if dev_codes:
        payload["dev_otp_codes"] = dev_codes
    return Response(payload)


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
            "admitted_at",
            "is_email_verified",
            "is_mobile_verified",
            "last_login_at",
            "hims_links",
        ]

    def get_hims_links(self, obj):
        return list(obj.hims_links.values("id", "hims_uhid", "verification_status", "verified_at"))


class PatientAdminSerializer(serializers.ModelSerializer):
    password = serializers.CharField(min_length=8, write_only=True, required=False)
    hims_links = serializers.SerializerMethodField()
    gender = serializers.ChoiceField(
        choices=["MALE", "FEMALE", "TRANSGENDER", "OTHER", "NOT_DISCLOSED"],
        required=False,
        allow_blank=True,
    )

    class Meta:
        model = PatientAccount
        fields = [
            "id", "full_name", "email", "mobile", "date_of_birth", "gender",
            "admitted_at", "password", "is_email_verified", "is_mobile_verified", "is_active",
            "hims_links", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at", "hims_links"]

    def validate_email(self, value):
        email = value.strip().lower()
        qs = PatientAccount.objects.filter(email=email)
        if self.instance:
            qs = qs.exclude(id=self.instance.id)
        if qs.exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return email

    def validate_mobile(self, value):
        try:
            mobile = normalize_indian_mobile(value)
        except Exception as exc:
            raise serializers.ValidationError(str(exc))
        qs = PatientAccount.objects.filter(mobile=mobile)
        if self.instance:
            qs = qs.exclude(id=self.instance.id)
        if qs.exists():
            raise serializers.ValidationError("An account with this mobile number already exists.")
        return mobile

    def validate(self, attrs):
        if self.instance and attrs.get("password") is None:
            attrs.pop("password", None)
        return attrs

    def create(self, validated_data):
        validated_data.pop("password", None)
        alphabet = string.ascii_letters + string.digits + "!@#$%"
        password = "".join(secrets.choice(alphabet) for _ in range(14))
        patient = PatientAccount(**validated_data)
        patient.set_password(password)
        patient.save()
        patient.temporary_password = password
        return patient

    def update(self, instance, validated_data):
        password = validated_data.pop("password", None)
        for key, value in validated_data.items():
            setattr(instance, key, value)
        if password:
            instance.set_password(password)
        instance.save()
        return instance

    def get_hims_links(self, obj):
        return list(obj.hims_links.values("id", "hims_uhid", "verification_status", "verified_at"))


class PatientHIMSLinkAdminSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source="patient_account.full_name", read_only=True)
    patient_email = serializers.EmailField(source="patient_account.email", read_only=True)

    class Meta:
        model = PatientHIMSLink
        fields = [
            "id", "patient_account", "patient_name", "patient_email", "hims_uhid",
            "verification_status", "verified_by", "verified_at", "created_at",
        ]
        read_only_fields = ["id", "verified_by", "verified_at", "created_at"]

    def validate_hims_uhid(self, value):
        uhid = value.strip().upper()
        qs = PatientHIMSLink.objects.filter(hims_uhid=uhid)
        if self.instance:
            qs = qs.exclude(id=self.instance.id)
        if qs.exists():
            raise serializers.ValidationError("This UHID is already linked to a patient.")
        return uhid


class PatientDischargeAdminSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source="patient_account.full_name", read_only=True)
    patient_email = serializers.EmailField(source="patient_account.email", read_only=True)

    class Meta:
        model = PatientDischargeRecord
        fields = [
            "id", "patient_account", "patient_name", "patient_email", "hims_uhid",
            "discharge_date", "discharge_time", "discharge_type", "summary", "status",
            "created_by", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_by", "created_at", "updated_at"]


class PatientRegisterSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    mobile = serializers.CharField(max_length=20)
    date_of_birth = serializers.DateField(required=False, allow_null=True)
    gender = serializers.ChoiceField(
        choices=["MALE", "FEMALE", "TRANSGENDER", "OTHER", "NOT_DISCLOSED"],
        required=False,
        allow_blank=True,
    )
    password = serializers.CharField(min_length=8, write_only=True, required=False)
    consent_granted = serializers.BooleanField()
    hims_uhid = serializers.CharField(max_length=64, required=False, allow_blank=True)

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

        hims_uhid = (ser.validated_data.get("hims_uhid") or "").strip().upper()
        if PatientAccount.objects.filter(email=email).exists():
            return Response({"detail": "An account with this email already exists."}, status=status.HTTP_400_BAD_REQUEST)
        if PatientAccount.objects.filter(mobile=mobile).exists():
            return Response({"detail": "An account with this mobile number already exists."}, status=status.HTTP_400_BAD_REQUEST)
        if hims_uhid and PatientHIMSLink.objects.filter(hims_uhid=hims_uhid).exists():
            return Response(
                {"detail": "This UHID is already linked to another patient account."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            alphabet = string.ascii_letters + string.digits + "!@#$%"
            temporary_password = "".join(secrets.choice(alphabet) for _ in range(14))
            patient = PatientAccount(
                full_name=ser.validated_data["full_name"].strip(),
                email=email,
                mobile=mobile,
                date_of_birth=ser.validated_data.get("date_of_birth"),
                gender=ser.validated_data.get("gender", ""),
            )
            patient.set_password(temporary_password)
            patient.save()

            if hims_uhid:
                PatientHIMSLink.objects.create(
                    patient_account=patient,
                    hims_uhid=hims_uhid,
                    verification_status=PatientHIMSLink.Status.PENDING,
                )

            ConsentRecord.objects.create(
                subject_ref=str(patient.id),
                consent_type=ConsentRecord.ConsentType.PORTAL,
                granted=True,
                ip_address=get_client_ip(request),
                user_agent=(request.META.get("HTTP_USER_AGENT") or "")[:300],
            )
            sent = send_mail(
                subject="Suyog Hospital — Your Patient Portal password",
                message=(
                    f"Hello {patient.full_name},\n\n"
                    "Your Patient Portal account has been created.\n"
                    f"Login email: {patient.email}\n"
                    f"Temporary password: {temporary_password}\n\n"
                    "Do not share this password with anyone."
                ),
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "no-reply@suyoghospital.example"),
                recipient_list=[patient.email],
                fail_silently=False,
            )
            if not sent:
                raise serializers.ValidationError({"email": "Account could not be created because the temporary password email could not be sent."})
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
        if not patient:
            return Response({"detail": "Invalid email, mobile number, or password."}, status=status.HTTP_401_UNAUTHORIZED)

        if (
            (patient.locked_until and patient.locked_until > timezone.now())
            or not patient.check_password(ser.validated_data["password"])
        ):
            patient.failed_login_count += 1
            if patient.failed_login_count >= settings.AUTH_LOCKOUT_MAX_FAILURES:
                patient.locked_until = timezone.now() + timedelta(minutes=settings.AUTH_LOCKOUT_MINUTES)
            patient.save(update_fields=["failed_login_count", "locked_until", "updated_at"])
            return _create_patient_login_mfa_response(patient, request)

        if not patient.is_email_verified or not patient.is_mobile_verified:
            return _create_patient_login_mfa_response(patient, request)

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
        changed = []
        if "email" in targets and not patient.is_email_verified:
            patient.is_email_verified = True
            changed.append("is_email_verified")
        if "sms" in targets and not patient.is_mobile_verified:
            patient.is_mobile_verified = True
            changed.append("is_mobile_verified")
        if patient.failed_login_count:
            patient.failed_login_count = 0
            changed.append("failed_login_count")
        if patient.locked_until:
            patient.locked_until = None
            changed.append("locked_until")
        if changed:
            patient.save(update_fields=[*changed, "updated_at"])
        log_audit(
            action=AuditLog.Action.LOGIN,
            module="patient_portal",
            request=request,
            actor_patient_id=patient.id,
        )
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


class PatientAdminListCreateView(generics.ListCreateAPIView):
    permission_classes = [HasRBACPermission]
    required_permission = "patient_portal.config"
    serializer_class = PatientAdminSerializer
    queryset = PatientAccount.objects.prefetch_related("hims_links").order_by("full_name", "email")

    def perform_create(self, serializer):
        with transaction.atomic():
            patient = serializer.save()
            temporary_password = getattr(patient, "temporary_password", "")
            sent = send_mail(
                subject="Suyog Hospital — Your Patient Portal account",
                message=(
                    f"Hello {patient.full_name},\n\n"
                    "Your Suyog Hospital Patient Portal account has been created.\n"
                    f"Login email: {patient.email}\n"
                    f"Temporary password: {temporary_password}\n\n"
                    "Do not share this password with anyone."
                ),
                from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "no-reply@suyoghospital.example"),
                recipient_list=[patient.email],
                fail_silently=False,
            )
            if not sent:
                raise serializers.ValidationError({"email": "Patient account could not be created because the temporary password email could not be sent."})
            log_audit(
                action=AuditLog.Action.CREATE,
                module="patient_portal",
                request=self.request,
                actor_user=self.request.user,
                entity_type="PatientAccount",
                entity_id=patient.id,
            )


class PatientAdminDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [HasRBACPermission]
    required_permission = "patient_portal.config"
    serializer_class = PatientAdminSerializer
    queryset = PatientAccount.objects.prefetch_related("hims_links").all()

    def perform_update(self, serializer):
        patient = serializer.save()
        log_audit(
            action=AuditLog.Action.UPDATE,
            module="patient_portal",
            request=self.request,
            actor_user=self.request.user,
            entity_type="PatientAccount",
            entity_id=patient.id,
        )


class PatientHIMSLinkAdminListCreateView(generics.ListCreateAPIView):
    permission_classes = [HasRBACPermission]
    required_permission = "patient_portal.config"
    serializer_class = PatientHIMSLinkAdminSerializer
    queryset = PatientHIMSLink.objects.select_related("patient_account", "verified_by").all()

    def perform_create(self, serializer):
        status_value = serializer.validated_data.get("verification_status", PatientHIMSLink.Status.PENDING)
        link = serializer.save(
            verified_by=self.request.user if status_value == PatientHIMSLink.Status.VERIFIED else None,
            verified_at=timezone.now() if status_value == PatientHIMSLink.Status.VERIFIED else None,
        )
        log_audit(
            action=AuditLog.Action.CREATE,
            module="patient_portal",
            request=self.request,
            actor_user=self.request.user,
            entity_type="PatientHIMSLink",
            entity_id=link.id,
            after_state={"hims_uhid": link.hims_uhid, "verification_status": link.verification_status},
        )


class PatientHIMSLinkAdminDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [HasRBACPermission]
    required_permission = "patient_portal.config"
    serializer_class = PatientHIMSLinkAdminSerializer
    queryset = PatientHIMSLink.objects.select_related("patient_account", "verified_by").all()

    def perform_update(self, serializer):
        status_value = serializer.validated_data.get("verification_status", serializer.instance.verification_status)
        link = serializer.save(
            verified_by=self.request.user if status_value == PatientHIMSLink.Status.VERIFIED else None,
            verified_at=timezone.now() if status_value == PatientHIMSLink.Status.VERIFIED else None,
        )
        log_audit(
            action=AuditLog.Action.UPDATE,
            module="patient_portal",
            request=self.request,
            actor_user=self.request.user,
            entity_type="PatientHIMSLink",
            entity_id=link.id,
            after_state={"hims_uhid": link.hims_uhid, "verification_status": link.verification_status},
        )


class PatientDischargeAdminListCreateView(generics.ListCreateAPIView):
    permission_classes = [HasRBACPermission]
    required_permission = "patient_portal.config"
    serializer_class = PatientDischargeAdminSerializer
    queryset = PatientDischargeRecord.objects.select_related("patient_account", "created_by").all()

    def perform_create(self, serializer):
        record = serializer.save(created_by=self.request.user)
        log_audit(
            action=AuditLog.Action.CREATE,
            module="patient_portal",
            request=self.request,
            actor_user=self.request.user,
            entity_type="PatientDischargeRecord",
            entity_id=record.id,
        )


class PatientDischargeAdminDetailView(generics.RetrieveUpdateDestroyAPIView):
    permission_classes = [HasRBACPermission]
    required_permission = "patient_portal.config"
    serializer_class = PatientDischargeAdminSerializer
    queryset = PatientDischargeRecord.objects.select_related("patient_account", "created_by").all()

    def perform_update(self, serializer):
        record = serializer.save()
        log_audit(
            action=AuditLog.Action.UPDATE,
            module="patient_portal",
            request=self.request,
            actor_user=self.request.user,
            entity_type="PatientDischargeRecord",
            entity_id=record.id,
        )


class PatientDischargeListView(APIView):
    authentication_classes = [PatientJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        verified_uhids = PatientHIMSLink.objects.filter(
            patient_account=request.user,
            verification_status=PatientHIMSLink.Status.VERIFIED,
        ).values_list("hims_uhid", flat=True)
        records = PatientDischargeRecord.objects.filter(
            patient_account=request.user,
            hims_uhid__in=verified_uhids,
            status=PatientDischargeRecord.Status.FINAL,
        )
        return Response(PatientDischargeAdminSerializer(records, many=True).data)


class PatientAppointmentsListView(APIView):
    authentication_classes = [PatientJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        appointments = Appointment.objects.filter(
            models.Q(email__iexact=request.user.email) | models.Q(mobile=request.user.mobile)
        ).select_related("department", "doctor")
        return Response(AppointmentPublicSummarySerializer(appointments, many=True).data)

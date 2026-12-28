import hashlib
import hmac
import json
import logging
import os
import secrets
import time
import urllib.error
import urllib.request
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from .models import OTPChallenge

logger = logging.getLogger(__name__)


class OTPCooldownError(Exception):
    """Raised when an OTP request arrives within the resend cooldown window."""


class OTPDeliveryError(Exception):
    """Raised when production Email or DLT SMS gateway is unconfigured or fails delivery."""


def _hash_code(code: str, group_id: uuid.UUID, channel: str) -> str:
    msg = f"{group_id}:{channel}:{code}".encode("utf-8")
    return hmac.new(settings.SECRET_KEY.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def _generate_otp_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _retry_call(fn, attempts: int = 2, delay_seconds: float = 0.25):
    last_exc = None
    for idx in range(attempts):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            if idx + 1 < attempts:
                time.sleep(delay_seconds)
    raise last_exc  # type: ignore[misc]


def dispatch_email_otp(email: str, code: str, purpose: str):
    """Send OTP via configured email backend; never fake success in production."""
    subject = "Suyog Hospital — Your Verification Code"
    message = (
        f"Your Suyog Hospital one-time verification code ({purpose}) is: {code}\n"
        f"This code expires in {settings.AUTH_OTP_TTL_SECONDS // 60} minutes. "
        "Never share this code with anyone."
    )
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "no-reply@suyoghospital.example")

    if not settings.DEBUG and not getattr(settings, "AUTH_OTP_DEV_ECHO", False):
        email_backend = getattr(settings, "EMAIL_BACKEND", "")
        if "console" in email_backend.lower() or "locmem" in email_backend.lower():
            raise OTPDeliveryError("Production email gateway (SMTP/SES) is not configured.")
        if not os.getenv("EMAIL_HOST") and "ses" not in email_backend.lower():
            raise OTPDeliveryError("EMAIL_HOST is not configured for production OTP delivery.")

    def _send():
        sent = send_mail(
            subject=subject,
            message=message,
            from_email=from_email,
            recipient_list=[email],
            fail_silently=False,
        )
        if not sent:
            raise OTPDeliveryError("Email gateway returned zero delivered messages.")

    try:
        _retry_call(_send, attempts=2, delay_seconds=0.2)
    except OTPDeliveryError:
        raise
    except Exception as exc:
        logger.error("Email OTP delivery failed for purpose=%s: %s", purpose, type(exc).__name__)
        raise OTPDeliveryError("Unable to send verification email right now.") from exc


def dispatch_sms_otp(mobile: str, code: str, purpose: str):
    """Send OTP via DLT-approved Indian SMS gateway; never fake success in production."""
    api_url = os.getenv("SMS_PROVIDER_URL", "").strip()
    api_key = os.getenv("SMS_API_KEY", "").strip()
    sender_id = os.getenv("SMS_SENDER_ID", "").strip()
    dlt_template_id = os.getenv("SMS_DLT_TEMPLATE_ID", "").strip()

    if not (api_url and api_key and sender_id and dlt_template_id):
        if settings.DEBUG or getattr(settings, "AUTH_OTP_DEV_ECHO", False):
            print(f"[DEV SMS OTP] To={mobile} Purpose={purpose} Code={code}")
            return
        raise OTPDeliveryError("Indian DLT SMS gateway is not configured.")

    payload = json.dumps(
        {
            "to": mobile,
            "sender_id": sender_id,
            "template_id": dlt_template_id,
            "message": f"Your Suyog Hospital OTP is {code}. Valid for {settings.AUTH_OTP_TTL_SECONDS // 60} mins.",
        }
    ).encode("utf-8")

    def _post():
        req = urllib.request.Request(
            api_url,
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            if not (200 <= resp.status < 300):
                raise OTPDeliveryError(f"SMS gateway returned HTTP {resp.status}.")

    try:
        _retry_call(_post, attempts=2, delay_seconds=0.2)
    except OTPDeliveryError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.error("SMS OTP delivery failed for purpose=%s: %s", purpose, type(exc).__name__)
        raise OTPDeliveryError("Unable to send verification SMS right now.") from exc


def create_otp_group(
    *,
    realm: str,
    email: str,
    mobile: str,
    purpose: str,
    channel_mode: str = "BOTH",
    enforce_cooldown: bool = True,
) -> tuple[uuid.UUID, dict[str, str]]:
    """Create hashed Email and/or SMS OTP challenges under one challenge_group_id."""
    cooldown = int(getattr(settings, "AUTH_OTP_RESEND_COOLDOWN_SECONDS", 60))
    if enforce_cooldown and cooldown > 0:
        cutoff = timezone.now() - timedelta(seconds=cooldown)
        targets = [t for t in [email.lower() if email else "", mobile or ""] if t]
        if targets and OTPChallenge.objects.filter(
            realm=realm,
            purpose=purpose,
            target_address__in=targets,
            created_at__gte=cutoff,
        ).exists():
            raise OTPCooldownError(f"Please wait {cooldown} seconds before requesting another verification code.")

    group_id = uuid.uuid4()
    expires_at = timezone.now() + timedelta(seconds=settings.AUTH_OTP_TTL_SECONDS)
    mode = (channel_mode or settings.AUTH_OTP_MODE).upper()
    channels = []
    if mode in ("EMAIL", "BOTH"):
        channels.append((OTPChallenge.Channel.EMAIL, email.lower()))
    if mode in ("SMS", "BOTH"):
        channels.append((OTPChallenge.Channel.SMS, mobile))

    dev_codes: dict[str, str] = {}
    created_ids = []
    try:
        for channel, target in channels:
            code = _generate_otp_code()
            ch = OTPChallenge.objects.create(
                challenge_group_id=group_id,
                realm=realm,
                channel=channel,
                target_address=target,
                purpose=purpose,
                code_hash=_hash_code(code, group_id, channel),
                expires_at=expires_at,
            )
            created_ids.append(ch.id)
            if channel == OTPChallenge.Channel.EMAIL:
                dispatch_email_otp(target, code, purpose)
            else:
                dispatch_sms_otp(target, code, purpose)
            if settings.AUTH_OTP_DEV_ECHO:
                dev_codes[channel.lower()] = code
    except OTPDeliveryError:
        if created_ids:
            OTPChallenge.objects.filter(id__in=created_ids).delete()
        raise

    return group_id, dev_codes


def verify_otp_group(
    *,
    challenge_group_id: uuid.UUID,
    realm: str,
    email_otp: str = "",
    mobile_otp: str = "",
) -> tuple[bool, str, dict[str, str]]:
    """Atomically verify all pending OTP challenges in a group. Returns (ok, error, targets)."""
    challenges = list(
        OTPChallenge.objects.filter(
            challenge_group_id=challenge_group_id,
            realm=realm,
            consumed_at__isnull=True,
        )
    )
    if not challenges:
        return False, "Invalid or already used OTP challenge.", {}

    now = timezone.now()
    if any(ch.expires_at <= now for ch in challenges):
        return False, "OTP has expired. Please request a new code.", {}

    if any(ch.attempts >= settings.AUTH_OTP_MAX_ATTEMPTS for ch in challenges):
        return False, "Too many invalid OTP attempts. Please request a new code.", {}

    provided = {
        OTPChallenge.Channel.EMAIL: (email_otp or "").strip(),
        OTPChallenge.Channel.SMS: (mobile_otp or "").strip(),
    }

    all_match = True
    targets: dict[str, str] = {}
    for ch in challenges:
        candidate = provided.get(ch.channel, "")
        expected = ch.code_hash
        actual = _hash_code(candidate, ch.challenge_group_id, ch.channel)
        if not candidate or not hmac.compare_digest(actual, expected):
            all_match = False
        targets[ch.channel.lower()] = ch.target_address

    if not all_match:
        for ch in challenges:
            ch.attempts += 1
            ch.save(update_fields=["attempts", "updated_at"])
        return False, "Invalid verification code(s).", {}

    for ch in challenges:
        ch.consumed_at = now
        ch.save(update_fields=["consumed_at", "updated_at"])

    return True, "", targets

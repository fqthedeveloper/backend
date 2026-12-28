from django.conf import settings
from django.db import models

SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "new_password",
    "otp",
    "email_otp",
    "mobile_otp",
    "code_hash",
    "access",
    "refresh",
    "token",
    "authorization",
}


def redact_sensitive(payload):
    if not isinstance(payload, dict):
        return payload
    cleaned = {}
    for key, val in payload.items():
        if key.lower() in SENSITIVE_KEYS:
            cleaned[key] = "[REDACTED]"
        elif isinstance(val, dict):
            cleaned[key] = redact_sensitive(val)
        else:
            cleaned[key] = val
    return cleaned


class AuditLog(models.Model):
    """Append-only immutable audit log (MSSQL-safe: uses SET_NULL on actor)."""

    class Action(models.TextChoices):
        LOGIN = "LOGIN", "Login"
        LOGIN_FAILED = "LOGIN_FAILED", "Login Failed"
        LOGOUT = "LOGOUT", "Logout"
        OTP_REQUEST = "OTP_REQUEST", "OTP Requested"
        OTP_VERIFY = "OTP_VERIFY", "OTP Verified"
        PASSWORD_RESET = "PASSWORD_RESET", "Password Reset"
        CREATE = "CREATE", "Create"
        UPDATE = "UPDATE", "Update"
        DELETE = "DELETE", "Delete"
        APPROVE = "APPROVE", "Approve"
        EXPORT = "EXPORT", "Export"
        ACCESS_DENIED = "ACCESS_DENIED", "Access Denied"

    actor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    actor_patient_id = models.UUIDField(null=True, blank=True, db_index=True)
    actor_role_snapshot = models.CharField(max_length=120, blank=True, default="")
    action = models.CharField(max_length=32, choices=Action.choices, db_index=True)
    module = models.CharField(max_length=60, db_index=True)
    entity_type = models.CharField(max_length=80, blank=True, default="")
    entity_id = models.CharField(max_length=80, blank=True, default="")
    before_state = models.JSONField(null=True, blank=True)
    after_state = models.JSONField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "audit_log"
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("AuditLog entries are immutable and cannot be modified.")
        self.before_state = redact_sensitive(self.before_state)
        self.after_state = redact_sensitive(self.after_state)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("AuditLog entries are immutable and cannot be deleted.")

    def __str__(self):
        return f"[{self.action}] {self.module} @ {self.created_at}"

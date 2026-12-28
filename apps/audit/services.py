from .models import AuditLog


def get_client_ip(request):
    if not request:
        return None
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def log_audit(
    *,
    action: str,
    module: str,
    request=None,
    actor_user=None,
    actor_patient_id=None,
    actor_role_snapshot: str = "",
    entity_type: str = "",
    entity_id: str = "",
    before_state=None,
    after_state=None,
):
    ua = request.META.get("HTTP_USER_AGENT", "")[:300] if request else ""
    return AuditLog.objects.create(
        actor_user=actor_user,
        actor_patient_id=actor_patient_id,
        actor_role_snapshot=actor_role_snapshot,
        action=action,
        module=module,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id else "",
        before_state=before_state,
        after_state=after_state,
        ip_address=get_client_ip(request),
        user_agent=ua,
    )

from rest_framework import generics, serializers

from apps.accounts.permissions import HasRBACPermission

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    actor_email = serializers.EmailField(source="actor_user.email", read_only=True, default=None)
    actor_patient_name = serializers.SerializerMethodField()
    actor_patient_email = serializers.SerializerMethodField()

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "actor_email",
            "actor_patient_id",
            "actor_patient_name",
            "actor_patient_email",
            "actor_role_snapshot",
            "action",
            "module",
            "entity_type",
            "entity_id",
            "before_state",
            "after_state",
            "ip_address",
            "created_at",
        ]

    def get_actor_patient(self, obj):
        if not obj.actor_patient_id:
            return None
        if hasattr(obj, "_actor_patient_cache"):
            return obj._actor_patient_cache
        from apps.patient_portal.models import PatientAccount

        obj._actor_patient_cache = PatientAccount.objects.filter(id=obj.actor_patient_id).first()
        return obj._actor_patient_cache

    def get_actor_patient_name(self, obj):
        patient = self.get_actor_patient(obj)
        return patient.full_name if patient else None

    def get_actor_patient_email(self, obj):
        patient = self.get_actor_patient(obj)
        return patient.email if patient else None


class AuditLogListView(generics.ListAPIView):
    serializer_class = AuditLogSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "audit.view"
    pagination_class = None

    def get_queryset(self):
        user = self.request.user
        qs = AuditLog.objects.select_related("actor_user").all()
        if not user.is_superuser:
            scope = user.get_effective_permissions().get("audit.view")
            if scope == "OWN_ONLY":
                qs = qs.filter(actor_user=user)
        module = (self.request.query_params.get("module") or "").strip()
        action = (self.request.query_params.get("action") or "").strip().upper()
        if module:
            qs = qs.filter(module__iexact=module)
        if action:
            qs = qs.filter(action=action)
        return qs[:250]

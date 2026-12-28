from rest_framework.permissions import BasePermission


class HasRBACPermission(BasePermission):
    """DRF permission checking effective permissions (Union Roles + ALLOW - DENY)."""

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        required = getattr(view, "required_permission", None)
        if not required:
            return True
        if request.user.is_superuser:
            return True
        effective = request.user.get_effective_permissions()
        if isinstance(required, (list, tuple, set)):
            return any(code in effective for code in required)
        return required in effective

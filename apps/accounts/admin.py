from django.contrib import admin

from .models import (
    OTPChallenge,
    Permission,
    Role,
    RolePermission,
    User,
    UserDeptScope,
    UserPermissionOverride,
    UserRole,
    UserSession,
)

admin.site.register(User)
admin.site.register(Role)
admin.site.register(Permission)
admin.site.register(RolePermission)
admin.site.register(UserRole)
admin.site.register(UserPermissionOverride)
admin.site.register(UserDeptScope)
admin.site.register(UserSession)
admin.site.register(OTPChallenge)

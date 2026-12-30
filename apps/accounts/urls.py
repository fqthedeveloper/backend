from django.urls import path

from .views import (
    PermissionListView,
    RoleListView,
    StaffLogoutView,
    StaffMeView,
    StaffOTPRequestView,
    StaffOTPVerifyView,
    StaffPasswordLoginView,
    StaffPasswordResetRequestView,
    StaffPasswordResetView,
    StaffProfilePhotoUploadView,
    StaffProfileIdentityRequestView,
    StaffProfileIdentityVerifyView,
    StaffTokenRefreshView,
    StaffUserDetailView,
    StaffUserListCreateView,
)

urlpatterns = [
    path("staff/login/password/", StaffPasswordLoginView.as_view(), name="staff-login-password"),
    path("staff/login/otp/request/", StaffOTPRequestView.as_view(), name="staff-otp-request"),
    path("staff/login/otp/verify/", StaffOTPVerifyView.as_view(), name="staff-otp-verify"),
    path("staff/token/refresh/", StaffTokenRefreshView.as_view(), name="staff-token-refresh"),
    path("staff/logout/", StaffLogoutView.as_view(), name="staff-logout"),
    path("staff/password/reset/request/", StaffPasswordResetRequestView.as_view(), name="staff-password-reset-request"),
    path("staff/password/reset/", StaffPasswordResetView.as_view(), name="staff-password-reset"),
    path("staff/me/", StaffMeView.as_view(), name="staff-me"),
    path("staff/profile/photo/", StaffProfilePhotoUploadView.as_view(), name="staff-profile-photo"),
    path("staff/profile/identity/request/", StaffProfileIdentityRequestView.as_view(), name="staff-profile-identity-request"),
    path("staff/profile/identity/verify/", StaffProfileIdentityVerifyView.as_view(), name="staff-profile-identity-verify"),
    path("staff/roles/", RoleListView.as_view(), name="staff-roles"),
    path("staff/permissions/", PermissionListView.as_view(), name="staff-permissions"),
    path("staff/users/", StaffUserListCreateView.as_view(), name="staff-users"),
    path("staff/users/<uuid:pk>/", StaffUserDetailView.as_view(), name="staff-user-detail"),
]

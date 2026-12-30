from django.urls import path

from .views import (
    PatientAdminDetailView,
    PatientAdminListCreateView,
    PatientDischargeAdminDetailView,
    PatientDischargeAdminListCreateView,
    PatientAppointmentsListView,
    PatientDischargeListView,
    PatientHIMSLinkAdminDetailView,
    PatientHIMSLinkAdminListCreateView,
    PatientHIMSLinkRequestView,
    PatientMeView,
    PatientOTPRequestView,
    PatientOTPVerifyView,
    PatientPasswordLoginView,
    PatientRegisterView,
    portal_status,
)

urlpatterns = [
    path("status/", portal_status, name="patient-portal-status"),
    path("register/", PatientRegisterView.as_view(), name="patient-register"),
    path("login/password/", PatientPasswordLoginView.as_view(), name="patient-login-password"),
    path("login/otp/request/", PatientOTPRequestView.as_view(), name="patient-otp-request"),
    path("login/otp/verify/", PatientOTPVerifyView.as_view(), name="patient-otp-verify"),
    path("me/", PatientMeView.as_view(), name="patient-me"),
    path("hims-link/", PatientHIMSLinkRequestView.as_view(), name="patient-hims-link"),
    path("discharges/", PatientDischargeListView.as_view(), name="patient-discharges"),
    path("appointments/", PatientAppointmentsListView.as_view(), name="patient-appointments"),
    path("admin/patients/", PatientAdminListCreateView.as_view(), name="admin-patient-list"),
    path("admin/patients/<uuid:pk>/", PatientAdminDetailView.as_view(), name="admin-patient-detail"),
    path("admin/hims-links/", PatientHIMSLinkAdminListCreateView.as_view(), name="admin-hims-link-list"),
    path("admin/hims-links/<uuid:pk>/", PatientHIMSLinkAdminDetailView.as_view(), name="admin-hims-link-detail"),
    path("admin/discharges/", PatientDischargeAdminListCreateView.as_view(), name="admin-patient-discharge-list"),
    path("admin/discharges/<uuid:pk>/", PatientDischargeAdminDetailView.as_view(), name="admin-patient-discharge-detail"),
]

from django.urls import path

from .views import (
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
]

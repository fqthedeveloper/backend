from django.urls import path

from .views import (
    AdminSiteSettingsView,
    ConsentRecordListView,
    DashboardStatsView,
    StaffMediaUploadView,
    public_site_settings,
)

urlpatterns = [
    path("settings/", public_site_settings, name="public-site-settings"),
    path("settings/manage/", AdminSiteSettingsView.as_view(), name="admin-site-settings"),
    path("dashboard/", DashboardStatsView.as_view(), name="admin-dashboard-stats"),
    path("consents/", ConsentRecordListView.as_view(), name="admin-consents"),
    path("upload/", StaffMediaUploadView.as_view(), name="admin-media-upload"),
]

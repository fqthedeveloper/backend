from django.urls import path

from .views import (
    CitationDetailView,
    CitationListCreateView,
    GBPLocationProfileView,
    GBPPostDetailView,
    GBPPostListCreateView,
)

urlpatterns = [
    path("profile/", GBPLocationProfileView.as_view(), name="gbp-profile"),
    path("posts/", GBPPostListCreateView.as_view(), name="gbp-posts"),
    path("posts/<uuid:pk>/", GBPPostDetailView.as_view(), name="gbp-posts-detail"),
    path("citations/", CitationListCreateView.as_view(), name="gbp-citations"),
    path("citations/<uuid:pk>/", CitationDetailView.as_view(), name="gbp-citations-detail"),
]

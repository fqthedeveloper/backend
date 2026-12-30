from rest_framework import serializers

from .models import ConsentRecord, SiteSettings


class PublicSiteSettingsSerializer(serializers.ModelSerializer):
    infrastructure_figures = serializers.SerializerMethodField()

    class Meta:
        model = SiteSettings
        fields = [
            "hospital_name",
            "tagline",
            "address_line",
            "city",
            "state",
            "postal_code",
            "reception_phone",
            "emergency_phone",
            "whatsapp_number",
            "official_email",
            "hospital_image_url",
            "google_maps_embed_url",
            "google_review_url",
            "working_hours_text",
            "figures_verified",
            "infrastructure_figures",
            "notice_banner_text",
            "notice_banner_active",
        ]

    def get_infrastructure_figures(self, obj):
        # Content integrity rule (PDF Sec 2, 26, 28): only expose bed figures once verified
        if not obj.figures_verified:
            return None
        return {
            "total_beds": obj.total_beds,
            "nicu_beds": obj.nicu_beds,
            "icu_beds": obj.icu_beds,
            "picu_beds": obj.picu_beds,
            "dialysis_units": obj.dialysis_units,
        }


class AdminSiteSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = SiteSettings
        fields = "__all__"
        read_only_fields = ["id", "created_at", "updated_at"]


class ConsentRecordSerializer(serializers.ModelSerializer):
    consent_type_label = serializers.CharField(source="get_consent_type_display", read_only=True)

    class Meta:
        model = ConsentRecord
        fields = [
            "id",
            "subject_ref",
            "consent_type",
            "consent_type_label",
            "policy_version",
            "granted",
            "ip_address",
            "created_at",
        ]

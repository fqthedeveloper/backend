from rest_framework import generics, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import HasRBACPermission

from .models import CitationDirectory, GBPLocationProfile, GBPPost


class GBPLocationProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = GBPLocationProfile
        fields = "__all__"


class GBPPostSerializer(serializers.ModelSerializer):
    class Meta:
        model = GBPPost
        fields = "__all__"


class CitationDirectorySerializer(serializers.ModelSerializer):
    class Meta:
        model = CitationDirectory
        fields = "__all__"


class GBPLocationProfileView(APIView):
    permission_classes = [HasRBACPermission]
    required_permission = "gbp.manage"

    def get(self, request):
        profile, _ = GBPLocationProfile.objects.get_or_create(business_name="Suyog Hospital")
        return Response(GBPLocationProfileSerializer(profile).data)

    def patch(self, request):
        profile, _ = GBPLocationProfile.objects.get_or_create(business_name="Suyog Hospital")
        ser = GBPLocationProfileSerializer(profile, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(ser.data)


class GBPPostListCreateView(generics.ListCreateAPIView):
    queryset = GBPPost.objects.all()
    serializer_class = GBPPostSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "gbp.manage"
    pagination_class = None


class GBPPostDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = GBPPost.objects.all()
    serializer_class = GBPPostSerializer
    permission_classes = [HasRBACPermission]
    required_permission = "gbp.manage"


class CitationListCreateView(generics.ListCreateAPIView):
    queryset = CitationDirectory.objects.all()
    serializer_class = CitationDirectorySerializer
    permission_classes = [HasRBACPermission]
    required_permission = "gbp.manage"
    pagination_class = None


class CitationDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = CitationDirectory.objects.all()
    serializer_class = CitationDirectorySerializer
    permission_classes = [HasRBACPermission]
    required_permission = "gbp.manage"

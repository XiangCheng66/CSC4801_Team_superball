"""Employer company profile endpoint (FP-EMP-1)."""
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from common.permissions import IsEmployer, require_workspace_owner
from employers.models import CompanyProfile
from employers.serializers import CompanyProfileSerializer, CompanyProfileWriteSerializer


class CompanyProfileView(APIView):
    """Read or replace the signed-in employer's company profile."""

    permission_classes = [IsAuthenticated, IsEmployer]

    def get(self, request, employer_id=None):
        require_workspace_owner(request.user, employer_id)
        profile = get_object_or_404(CompanyProfile, user=request.user)
        return Response({"data": CompanyProfileSerializer(profile).data})

    def put(self, request, employer_id=None):
        require_workspace_owner(request.user, employer_id)
        serializer = CompanyProfileWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile, created = CompanyProfile.objects.update_or_create(
            user=request.user,
            defaults=serializer.validated_data,
        )
        return Response(
            {"data": CompanyProfileSerializer(profile).data},
            status=201 if created else 200,
        )

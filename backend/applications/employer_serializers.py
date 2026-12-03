"""Serializer inputs for the employer applicant workflows (FP-EMP-3)."""
from accounts.serializers import StrictSerializer
from applications.models import APPLICATION_STATUSES
from common.fields import ChoiceField


class ApplicationStatusInput(StrictSerializer):
    """Only the four course statuses are accepted; nothing else is writable."""

    status = ChoiceField(choices=APPLICATION_STATUSES)

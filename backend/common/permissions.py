from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotAuthenticated, PermissionDenied
from rest_framework.permissions import BasePermission


class IsCandidate(BasePermission):
    message = "This operation requires the Candidate role."

    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role == "Candidate"


class IsEmployer(BasePermission):
    message = "This operation requires the Employer role."

    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role == "Employer"


def require_workspace_owner(user, employer_id):
    if employer_id is not None and employer_id != user.pk:
        raise PermissionDenied("The signed-in employer changed.", code="workspace_account_changed")


def get_owned_object(queryset, user, *, owner_field="owner_id", **lookup):
    """Authorize an explicit owner ID before resolving the object.

    Views must check their required role before calling this helper. For future
    models pass their owning user-ID attribute, e.g. employer_id or candidate_id.
    When the lookup only identifies a resource, verify ownership on the result.
    """
    if not user.is_authenticated:
        raise NotAuthenticated()
    if lookup.get(owner_field, user.pk) == user.pk:
        obj = get_object_or_404(queryset, **lookup)
        if getattr(obj, owner_field) == user.pk:
            return obj
    raise PermissionDenied("You do not own this resource.")

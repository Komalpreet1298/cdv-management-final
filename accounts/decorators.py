"""
Shared role-based access control.

WHY one shared decorator: every gated view in this project uses
`role_required(...)` instead of copy-pasting role checks into each view.
Authorisation rules therefore live in ONE place — change here, applies
everywhere.

Usage:

    from accounts.decorators import role_required

    @role_required("warden", "sdm_dc")
    def review_queue(request):
        ...
"""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


def role_required(*allowed_roles):
    """
    Gate a view to specific User.roles.

    Behaviour:
    - Anonymous visitors are sent to the login page first.
    - Logged-in users whose `role` is not in allowed_roles get an explicit
      403 page (we raise PermissionDenied rather than redirecting silently,
      so denials are visible in logs and never look like a broken link).
    """

    def decorator(view_func):
        @wraps(view_func)
        @login_required  # step 1: make sure someone is logged in
        def _wrapped(request, *args, **kwargs):  # step 2: check their role
            if request.user.role not in allowed_roles:
                raise PermissionDenied(
                    f"Role '{request.user.role}' may not open this page."
                )
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator

"""
Approval workflow: turning a citizen's application into a volunteer account.

Kept in its own small module (not inside the view) so the business logic is
easy to read on its own and easy to test.
"""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Max

from enrolment.models import EnrolmentApplication

from .models import AuditLog, VolunteerProfile

User = get_user_model()


def log_audit_action(actor, action, module_name, object_name, object_type="", object_id=None, details=""):
    """Persist a human-readable activity record for admin review."""
    if not actor:
        return None
    return AuditLog.objects.create(
        actor=actor,
        action=action,
        module_name=module_name,
        object_name=object_name,
        object_type=object_type,
        object_id=object_id,
        details=details,
    )


def next_token_for_batch(batch: int) -> int:
    """Highest token used in this batch so far, plus one (batches start at 1)."""
    current_max = VolunteerProfile.objects.filter(batch=batch).aggregate(m=Max("token_number"))["m"]
    return (current_max or 0) + 1


@transaction.atomic  # everything below succeeds together or not at all
def approve_application(request, application_id):
    """
    Approve an enrolment application and create the volunteer account.

    WHY approval is the trigger for account creation (design-doc flagged spot):
    citizens apply in bulk but only some are accepted. Creating accounts at
    submission time would fill the users table with rejected/never-reviewed
    people — a security and privacy liability (every account is a potential
    way in). So the User + VolunteerProfile rows are born ONLY here, at the
    moment a human reviewer says "yes", and the applicant gets credentials
    through a set-password link they alone complete.

    Race-safety note: two wardens clicking Approve on the same application at
    the same time must not create two accounts. We lock the application row
    with select_for_update() and re-check its status INSIDE the transaction;
    the second click then sees status != pending and does nothing.
    """
    application = (
        EnrolmentApplication.objects.select_for_update().get(id=application_id)
    )
    if application.status != EnrolmentApplication.Status.PENDING:
        return None  # already handled by another reviewer — do nothing

    batch = settings.CDVMS_CURRENT_BATCH

    user = User(
        # The applicant's name is the login username they requested.
        username=application.name.strip(),
        email=application.email,
        first_name=application.name.strip(),
        role=User.Role.VOLUNTEER,
        phone=application.phone,
    )
    # The applicant chose this password during enrolment. It was hashed by
    # EnrolmentApplicationForm and is assigned without ever exposing plaintext.
    if application.password_hash:
        user.password = application.password_hash
    else:
        user.set_unusable_password()
    user.save()

    profile = VolunteerProfile(
        user=user,
        address=application.address,
        batch=batch,
        token_number=next_token_for_batch(batch),
    )
    profile.volunteer_id_code = f"CDV-B{profile.batch}-T{profile.token_number:03d}"
    profile.save()

    application.status = EnrolmentApplication.Status.APPROVED
    application.reviewed_by = request.user
    application.save()

    log_audit_action(
        request.user,
        AuditLog.Action.APPROVED,
        "Enrolment",
        application.name,
        "EnrolmentApplication",
        application.id,
        f"Approved application for {application.name} and created volunteer {user.username}.",
    )

    return profile


@transaction.atomic
def reject_application(request, application_id):
    """Mark an application rejected. No account is created (see approve_application)."""
    application = (
        EnrolmentApplication.objects.select_for_update().get(id=application_id)
    )
    if application.status != EnrolmentApplication.Status.PENDING:
        return False
    application.status = EnrolmentApplication.Status.REJECTED
    application.reviewed_by = request.user
    application.save()

    log_audit_action(
        request.user,
        AuditLog.Action.REJECTED,
        "Enrolment",
        application.name,
        "EnrolmentApplication",
        application.id,
        f"Rejected application for {application.name}.",
    )
    return True

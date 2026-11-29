"""Business operations and derived statistics for volunteer management."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q

from attendance.models import Attendance

from .models import AuditLog, VolunteerProfile, VolunteerSkill
from .services import log_audit_action, next_token_for_batch

User = get_user_model()


def profile_name(profile):
    """Return a readable name without copying account identity into the profile."""
    return profile.user.get_full_name() or profile.user.username


def create_volunteer(actor, contact_data, profile_data, password):
    """Create an account and linked profile while storing only a password hash."""
    with transaction.atomic():
        user = User(
            **contact_data,
            role=User.Role.VOLUNTEER,
        )
        user.set_password(password)
        user.save()

        batch = settings.CDVMS_CURRENT_BATCH
        profile = VolunteerProfile(
            user=user,
            batch=batch,
            token_number=next_token_for_batch(batch),
            **profile_data,
        )
        profile.volunteer_id_code = f"CDV-B{batch}-T{profile.token_number:03d}"
        profile.save()
        log_audit_action(
            actor,
            AuditLog.Action.CREATED,
            "Volunteer Management",
            profile_name(profile),
            "VolunteerProfile",
            profile.pk,
            "Created a volunteer account and profile.",
        )
    return profile


def attendance_summary(user):
    """Calculate assignment and attendance totals from real attendance rows."""
    counts = Attendance.objects.filter(volunteer=user).aggregate(
        assigned=Count("id"),
        present=Count("id", filter=Q(status=Attendance.Status.PRESENT)),
        absent=Count("id", filter=Q(status=Attendance.Status.ABSENT)),
        late=Count("id", filter=Q(status=Attendance.Status.LATE)),
    )
    counts["attended"] = counts["present"] + counts["late"]
    counts["percentage"] = round(counts["attended"] * 100 / counts["assigned"]) if counts["assigned"] else 0
    return counts


def log_skill_changes(actor, profile, previous_skill_ids):
    """Audit each skill addition or removal with the existing audit helper."""
    current_skills = {skill.pk: skill for skill in profile.skills.all()}
    previous_skills = {
        skill.pk: skill for skill in VolunteerSkill.objects.filter(pk__in=previous_skill_ids)
    }
    for skill_id in current_skills.keys() - previous_skills.keys():
        skill = current_skills[skill_id]
        log_audit_action(
            actor,
            AuditLog.Action.CREATED,
            "Volunteer Management",
            skill.name,
            "VolunteerSkill",
            skill.pk,
            f"Added skill to volunteer {profile_name(profile)}.",
        )
    for skill_id in previous_skills.keys() - current_skills.keys():
        skill = previous_skills[skill_id]
        log_audit_action(
            actor,
            AuditLog.Action.DELETED,
            "Volunteer Management",
            skill.name,
            "VolunteerSkill",
            skill.pk,
            f"Removed skill from volunteer {profile_name(profile)}.",
        )
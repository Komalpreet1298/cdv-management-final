from django.db import migrations


DEFAULT_SKILLS = (
    "First Aid",
    "Crowd Management",
    "Disaster Management",
    "Traffic Management",
    "Event Management",
    "Communication",
    "Computer Skills",
    "Driving",
    "Leadership",
    "Other",
)


def add_default_skills(apps, schema_editor):
    VolunteerSkill = apps.get_model("accounts", "VolunteerSkill")
    for skill_name in DEFAULT_SKILLS:
        VolunteerSkill.objects.get_or_create(name=skill_name)


def remove_default_skills(apps, schema_editor):
    VolunteerSkill = apps.get_model("accounts", "VolunteerSkill")
    VolunteerSkill.objects.filter(name__in=DEFAULT_SKILLS).delete()


class Migration(migrations.Migration):
    dependencies = [("accounts", "0004_volunteerskill_volunteerprofile_skills_and_more")]

    operations = [migrations.RunPython(add_default_skills, remove_default_skills)]
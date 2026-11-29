from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_seed_volunteer_skills"),
    ]

    operations = [
        migrations.AddField(
            model_name="volunteerprofile",
            name="warden_assigned_skills",
            field=models.ManyToManyField(
                blank=True,
                related_name="warden_assigned_profiles",
                to="accounts.volunteerskill",
            ),
        ),
    ]
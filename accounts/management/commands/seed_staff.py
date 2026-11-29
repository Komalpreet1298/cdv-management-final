"""
`seed_staff` — create the first staff accounts from .env values.

WHY this exists: a fresh database has no accounts, so nobody can log into
Django admin to review enrolments. This command reads credentials from the
environment (.env) instead of hardcoding passwords in the repository — that
is the production-safe way to bootstrap.

Usage:
    python manage.py seed_staff

Set these in .env (see .env.example):
    SEED_ADMIN_USERNAME, SEED_ADMIN_EMAIL, SEED_ADMIN_PASSWORD

The account is created as an SDM/DC superuser, i.e. the district-level admin
who can then create Warden Head accounts from Django admin.
"""

import os

from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model

User = get_user_model()


class Command(BaseCommand):
    help = "Create the initial SDM/DC admin account from SEED_* variables in .env"

    def handle(self, *args, **options):
        username = os.environ.get("SEED_ADMIN_USERNAME")
        email = os.environ.get("SEED_ADMIN_EMAIL")
        password = os.environ.get("SEED_ADMIN_PASSWORD")

        if not (username and email and password):
            self.stdout.write(self.style.ERROR(
                "Set SEED_ADMIN_USERNAME, SEED_ADMIN_EMAIL and SEED_ADMIN_PASSWORD "
                "in your .env first (see .env.example)."
            ))
            return

        if User.objects.filter(username=username).exists():
            self.stdout.write(self.style.WARNING(f"User '{username}' already exists — nothing done."))
            return

        user = User.objects.create_superuser(
            username=username,
            email=email,
            password=password,
        )
        # The top admin is the SDM/DC: highest role, sees everything.
        user.role = User.Role.SDM_DC
        user.save()

        self.stdout.write(self.style.SUCCESS(
            f"Created SDM/DC admin '{username}'. "
            "Change this password before any real deployment!"
        ))

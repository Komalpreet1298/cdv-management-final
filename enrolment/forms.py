"""
Enrolment form — the public form a citizen fills to apply.

We use a ModelForm so the fields, types and required-ness come straight from
EnrolmentApplication; we only add the extra validation Django can't guess:
that the phone number looks like a real Indian mobile number.
"""

import re

from django import forms
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.utils.translation import gettext_lazy as _

from .models import EnrolmentApplication

# 10-digit Indian mobile: starts 6-9. Optional +91 / 0 prefix with optional
# space or hyphen after it. Examples accepted: 9876543210, +91 98765 43210,
# 098765-43210 → the separators are stripped before saving.
PHONE_RE = re.compile(r"^(?:\+91|0)?[\s-]?[6-9]\d{9}$")


class EnrolmentApplicationForm(forms.ModelForm):
    name = forms.CharField(
        label=_("Username"),
        help_text=_("This exact value will be used to log in after approval."),
    )
    password = forms.CharField(
        label=_("Create password"),
        widget=forms.PasswordInput,
        help_text=_("Use at least 8 characters. You will use this password to log in after approval."),
    )
    password_confirmation = forms.CharField(
        label=_("Confirm password"),
        widget=forms.PasswordInput,
    )

    class Meta:
        model = EnrolmentApplication
        # Citizens only fill these four; status/applied_at/reviewed_by are set
        # by the system, never by the person applying.
        fields = ["name", "phone", "email", "address", "password", "password_confirmation"]
        labels = {
            "phone": _("Phone"),
            "email": _("Email"),
            "address": _("Address"),
        }

    def clean_password(self):
        password = self.cleaned_data["password"]
        validate_password(password)
        return password

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        confirmation = cleaned_data.get("password_confirmation")
        if password and confirmation and password != confirmation:
            self.add_error("password_confirmation", _("The passwords do not match."))
        return cleaned_data

    def save(self, commit=True):
        application = super().save(commit=False)
        application.password_hash = make_password(self.cleaned_data["password"])
        if commit:
            application.save()
        return application

    def clean_phone(self):
        """Normalise the phone to bare 10 digits or raise a friendly error."""
        raw = self.cleaned_data["phone"].strip()
        if not PHONE_RE.match(raw.replace(" ", "").replace("-", "")):
            raise forms.ValidationError(
                _("Enter a valid 10-digit Indian mobile number (e.g. 9876543210).")
            )
        digits = re.sub(r"\D", "", raw)[-10:]  # keep just the 10 local digits
        return digits

    def clean_name(self):
        """Validate the username before the application reaches approval."""
        username = self.cleaned_data["name"].strip()
        from django.contrib.auth import get_user_model

        if get_user_model().objects.filter(username=username).exists():
            raise forms.ValidationError(_("That username is already in use. Choose another one."))
        if EnrolmentApplication.objects.filter(
            name=username,
            status=EnrolmentApplication.Status.PENDING,
        ).exists():
            raise forms.ValidationError(
                _("That username already has a pending application. Choose another one.")
            )
        return username

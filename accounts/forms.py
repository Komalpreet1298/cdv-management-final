"""Forms for volunteer self-service and staff volunteer management."""

import re

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth import get_user_model
from django.utils.translation import gettext_lazy as _

from .models import VolunteerAvailability, VolunteerProfile, VolunteerSkill, VolunteerTraining

User = get_user_model()
PHONE_RE = re.compile(r"^(?:\+91|0)?[6-9]\d{9}$")
FORM_LABELS = {
    "First name": _("First name"),
    "Last name": _("Last name"),
    "Email": _("Email"),
    "Email address": _("Email address"),
    "Phone": _("Phone"),
    "Address": _("Address"),
    "Blood group": _("Blood group"),
    "Status": _("Status"),
    "Name": _("Name"),
    "Provider": _("Provider"),
    "Completed on": _("Completed on"),
    "Expires on": _("Expires on"),
    "Certificate": _("Certificate"),
    "Date": _("Date"),
    "Start time": _("Start time"),
    "End time": _("End time"),
    "Is available": _("Is available"),
    "Notes": _("Notes"),
}


class BootstrapFormMixin:
    """Apply the project's existing Bootstrap control classes to bound fields."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.label = FORM_LABELS.get(str(field.label), _(str(field.label)))
            class_name = "form-select" if isinstance(
                field.widget, (forms.Select, forms.SelectMultiple)
            ) else "form-control"
            field.widget.attrs["class"] = (
                f"{field.widget.attrs.get('class', '')} {class_name}".strip()
            )


class VolunteerContactForm(BootstrapFormMixin, forms.ModelForm):
    """Edit the account's existing name, email, and phone fields."""

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "phone"]
        widgets = {
            "first_name": forms.TextInput(attrs={"autocomplete": "given-name"}),
            "last_name": forms.TextInput(attrs={"autocomplete": "family-name"}),
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "phone": forms.TelInput(attrs={"autocomplete": "tel"}),
        }

    def clean_phone(self):
        raw_phone = self.cleaned_data["phone"].strip()
        if not raw_phone:
            return ""
        compact_phone = raw_phone.replace(" ", "").replace("-", "")
        if not PHONE_RE.fullmatch(compact_phone):
            raise forms.ValidationError(_("Enter a valid Indian mobile number."))
        return re.sub(r"\D", "", raw_phone)[-10:]


class VolunteerCreateForm(VolunteerContactForm):
    """Create a volunteer account with a validated, hashed initial password."""

    email = forms.EmailField(required=True)
    password = forms.CharField(widget=forms.PasswordInput, label=_("Initial password"))
    password_confirmation = forms.CharField(widget=forms.PasswordInput, label=_("Confirm password"))

    class Meta(VolunteerContactForm.Meta):
        fields = ["username", "first_name", "last_name", "email", "phone"]
        widgets = {
            **VolunteerContactForm.Meta.widgets,
            "username": forms.TextInput(attrs={"autocomplete": "username"}),
        }

    def clean_password(self):
        password = self.cleaned_data["password"]
        validate_password(password, user=User(**{
            "username": self.data.get("username", ""),
            "email": self.data.get("email", ""),
            "first_name": self.data.get("first_name", ""),
            "last_name": self.data.get("last_name", ""),
        }))
        return password

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        confirmation = cleaned_data.get("password_confirmation")
        if password and confirmation and password != confirmation:
            self.add_error("password_confirmation", _("The passwords do not match."))
        return cleaned_data


class VolunteerProfileForm(BootstrapFormMixin, forms.ModelForm):
    """Manage staff-owned profile details and status."""

    class Meta:
        model = VolunteerProfile
        fields = ["address", "blood_group", "status"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3})}


class VolunteerSkillsForm(forms.Form):
    """Assign catalog skills and optionally add one new skill to the catalog."""

    skills = forms.ModelMultipleChoiceField(
        queryset=VolunteerSkill.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label=_("Assigned skills"),
    )
    new_skill = forms.CharField(
        required=False,
        max_length=80,
        label=_("Add a new skill"),
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": _("e.g. Radio Operations")}),
    )

    def __init__(self, *args, profile=None, staff_managed=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["skills"].queryset = VolunteerSkill.objects.order_by("name")
        if staff_managed:
            self.fields["skills"].label = _("Skills assigned by staff")
            self.fields["new_skill"].label = _("Add and assign a new skill")
            if profile is not None and not self.is_bound:
                self.initial["skills"] = profile.warden_assigned_skills.values_list("pk", flat=True)
        elif profile is not None:
            locked_skills = profile.warden_assigned_skills.all()
            self.fields["skills"].queryset = self.fields["skills"].queryset.exclude(
                pk__in=locked_skills.values("pk")
            )
            if not self.is_bound:
                self.initial["skills"] = profile.skills.exclude(
                    pk__in=locked_skills.values("pk")
                ).values_list("pk", flat=True)

    def clean_new_skill(self):
        name = self.cleaned_data["new_skill"].strip()
        if name and VolunteerSkill.objects.filter(name__iexact=name).exists():
            raise forms.ValidationError(_("That skill already exists. Select it from the list instead."))
        return name


class VolunteerSelfProfileForm(BootstrapFormMixin, forms.ModelForm):
    """Allow volunteers to update personal profile details without status access."""

    class Meta:
        model = VolunteerProfile
        fields = ["address", "blood_group"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3})}


class VolunteerTrainingForm(BootstrapFormMixin, forms.ModelForm):
    """Validate training dates and private PDF certificate uploads."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["certificate"].widget.attrs["accept"] = ".pdf,application/pdf"

    class Meta:
        model = VolunteerTraining
        fields = ["name", "provider", "completed_on", "expires_on", "certificate"]
        widgets = {
            "completed_on": forms.DateInput(attrs={"type": "date"}),
            "expires_on": forms.DateInput(attrs={"type": "date"}),
        }


class VolunteerAvailabilityForm(BootstrapFormMixin, forms.ModelForm):
    """Capture one available or unavailable period on a specific date."""

    class Meta:
        model = VolunteerAvailability
        fields = ["date", "start_time", "end_time", "is_available", "notes"]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}),
            "start_time": forms.TimeInput(attrs={"type": "time"}),
            "end_time": forms.TimeInput(attrs={"type": "time"}),
        }


class VolunteerFilterForm(BootstrapFormMixin, forms.Form):
    """Validate staff list filters, including a time-specific availability query."""

    q = forms.CharField(required=False, label=_("Search"), max_length=150)
    status = forms.ChoiceField(
        required=False,
        choices=[("", _("All statuses")), *VolunteerProfile.Status.choices],
    )
    skill = forms.ModelChoiceField(
        required=False,
        queryset=VolunteerSkill.objects.none(),
        empty_label=_("All skills"),
    )
    training = forms.ChoiceField(required=False, choices=[("", _("All training"))])
    availability_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        label=_("Available on"),
    )
    availability_start = forms.TimeField(
        required=False,
        widget=forms.TimeInput(attrs={"type": "time"}),
        label=_("From"),
    )
    availability_end = forms.TimeField(
        required=False,
        widget=forms.TimeInput(attrs={"type": "time"}),
        label=_("Until"),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["skill"].queryset = VolunteerSkill.objects.order_by("name")
        training_names = (
            VolunteerTraining.objects.order_by("name")
            .values_list("name", flat=True)
            .distinct()
        )
        self.fields["training"].choices += [(name, name) for name in training_names]

    def clean(self):
        cleaned_data = super().clean()
        start = cleaned_data.get("availability_start")
        end = cleaned_data.get("availability_end")
        if bool(start) != bool(end):
            raise forms.ValidationError(_("Choose both availability start and end times."))
        if start and end and start >= end:
            self.add_error("availability_end", _("End time must be later than start time."))
        if (start or end) and not cleaned_data.get("availability_date"):
            self.add_error("availability_date", _("Choose a date when filtering by time."))
        return cleaned_data
"""Forms and strict upload validation for public civic issue reporting."""

from io import BytesIO

from django import forms
from PIL import Image, UnidentifiedImageError

MAX_IMAGE_BYTES = 5 * 1024 * 1024
ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG", "WEBP"}


def validate_civic_image(upload):
    """Check size and decode the actual image instead of trusting its filename/MIME."""
    if not upload:
        return
    if upload.size > MAX_IMAGE_BYTES:
        raise forms.ValidationError("The photograph must be 5 MB or smaller.")
    try:
        upload.seek(0)
        image = Image.open(upload)
        image.verify()
        if image.format not in ALLOWED_IMAGE_FORMATS:
            raise forms.ValidationError("Upload a JPEG, PNG, or WEBP image.")
        # Reopen and fully decode: verify() checks structure but does not decode pixels.
        upload.seek(0)
        Image.open(BytesIO(upload.read())).load()
    except forms.ValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise forms.ValidationError("This file is not a valid supported image.")
    finally:
        upload.seek(0)


class CivicIssueAnalysisForm(forms.Form):
    """First step: collect the photo, location, optional details, and AI consent."""
    image = forms.ImageField(validators=[validate_civic_image])
    location = forms.CharField(max_length=240, label="Location")
    description = forms.CharField(required=False, max_length=3000, widget=forms.Textarea)
    ai_consent = forms.BooleanField(
        label="I agree to send this photograph to Google Gemini for automated analysis.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            field.widget.attrs["class"] = "form-check-input" if name == "ai_consent" else "form-control"
        self.fields["image"].widget.attrs["accept"] = ".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
        self.fields["description"].widget.attrs["rows"] = 3


class CivicIssueConfirmationForm(forms.Form):
    """Second step: citizen reviews and confirms the report before it is saved."""
    manual_override = forms.BooleanField(
        required=False,
        label="I confirm this concerns a public/shared civic space and request human review.",
    )
    category = forms.ChoiceField(choices=())
    title = forms.CharField(max_length=160)
    description = forms.CharField(required=False, max_length=3000, widget=forms.Textarea)
    location = forms.CharField(max_length=240)

    def __init__(self, *args, **kwargs):
        from enrolment.models import CivicIssueReport

        super().__init__(*args, **kwargs)
        self.fields["category"].choices = [("", "Choose a category")] + list(CivicIssueReport.Category.choices)
        for field in self.fields.values():
            if isinstance(field, forms.BooleanField):
                field.widget.attrs["class"] = "form-check-input"
            else:
                field.widget.attrs["class"] = "form-select" if isinstance(field, forms.ChoiceField) else "form-control"
        self.fields["description"].widget.attrs["rows"] = 4

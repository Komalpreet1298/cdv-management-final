"""Validation for privately stored volunteer certification documents."""

from django.core.exceptions import ValidationError


MAX_TRAINING_DOCUMENT_SIZE = 10 * 1024 * 1024


def validate_training_document(upload):
    """Accept PDF certificates only and reject oversized or non-PDF uploads."""
    if upload.size > MAX_TRAINING_DOCUMENT_SIZE:
        raise ValidationError("Certificate files must be 10 MB or smaller.")

    current_position = upload.tell()
    signature = upload.read(5)
    upload.seek(current_position)
    if signature != b"%PDF-":
        raise ValidationError("Upload a valid PDF certificate.")
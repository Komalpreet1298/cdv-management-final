"""Private file storage for volunteer certification documents."""

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateTrainingDocumentStorage(FileSystemStorage):
    """Store certificates outside MEDIA_ROOT so public media URLs cannot serve them."""

    def __init__(self):
        super().__init__(location=settings.BASE_DIR / "private_media", base_url=None)
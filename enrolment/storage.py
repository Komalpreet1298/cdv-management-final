"""Private local storage for citizen-submitted civic-issue photographs."""

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateCivicIssuePhotoStorage(FileSystemStorage):
    """Keep report images outside MEDIA_ROOT so a guessed URL cannot expose them."""

    def __init__(self):
        super().__init__(location=settings.BASE_DIR / "private_media", base_url=None)

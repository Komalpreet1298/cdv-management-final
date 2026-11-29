from importlib import import_module

from django.apps import AppConfig
from django.conf import settings


class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'accounts'

    def ready(self):
        for module_path in settings.CDVMS_ASSISTANT_TOOL_MODULES:
            import_module(module_path)

"""Stored official updates shown on the public Civil Defence notice board."""

from django.db import models
from django.utils.translation import gettext_lazy as _


class CivilDefenceNewsItem(models.Model):
    """A plain-text snapshot of an update published by an approved official feed."""

    class Category(models.TextChoices):
        NEWS = "news", _("Civil Defence news")
        ANNOUNCEMENT = "announcement", _("Government announcement")
        DISASTER = "disaster", _("Disaster management")
        TRAINING = "training", _("Training programme")
        NOTICE = "notice", _("Public notice")

    source_key = models.CharField(max_length=64, db_index=True)
    source_name = models.CharField(max_length=160)
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=20, choices=Category.choices, db_index=True)
    published_at = models.DateTimeField(db_index=True)
    url = models.URLField(max_length=500, unique=True)
    fetched_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-published_at", "-pk"]
        verbose_name = _("Civil Defence news item")
        verbose_name_plural = _("Civil Defence news items")

    def __str__(self):
        return self.title

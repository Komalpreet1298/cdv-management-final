from django.contrib import admin

from .models import CivilDefenceNewsItem


@admin.register(CivilDefenceNewsItem)
class CivilDefenceNewsItemAdmin(admin.ModelAdmin):
    list_display = ("title", "source_name", "category", "published_at")
    list_filter = ("category", "source_name")
    search_fields = ("title", "description")
    readonly_fields = ("fetched_at",)
    ordering = ("-published_at",)

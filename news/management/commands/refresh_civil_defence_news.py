"""Refresh the dashboard's official RSS feeds from a scheduler or command line."""

from django.core.management.base import BaseCommand, CommandError

from news.ingestion import NewsFeedError, refresh_news


class Command(BaseCommand):
    help = "Refresh official Civil Defence news feeds."

    def handle(self, *args, **options):
        try:
            result = refresh_news()
        except NewsFeedError as error:
            raise CommandError(str(error)) from None

        self.stdout.write(
            self.style.SUCCESS(
                f"Refreshed {len(result['successful_sources'])} source(s); "
                f"added {result['new_or_updated']} new item(s)."
            )
        )
        for source, error in result["failures"]:
            self.stderr.write(
                self.style.WARNING(f"Unavailable source {source.source_key}: {error}")
            )

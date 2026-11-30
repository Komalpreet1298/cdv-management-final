"""Build the local index from approved government pages and documents."""

from django.core.management.base import BaseCommand, CommandError

from enrolment.public_assistant.ingestion import (
    SourceIngestionError,
    rebuild_knowledge_index,
)


class Command(BaseCommand):
    help = "Refresh the public Civil Defence chatbot's official-source knowledge index."

    def add_arguments(self, parser):
        parser.add_argument(
            "--local-only",
            action="store_true",
            help=(
                "Build from the approved local knowledge base without fetching "
                "live official websites."
            ),
        )

    def handle(self, *args, **options):
        try:
            result = rebuild_knowledge_index(
                fetch_official_sources=not options["local_only"],
            )
        except SourceIngestionError as error:
            raise CommandError(str(error)) from None

        self.stdout.write(
            self.style.SUCCESS(
                "Built public knowledge index with "
                f"{result['source_count']} sources and {result['chunk_count']} chunks."
            )
        )
        for source, error in result["failed_optional_sources"]:
            self.stderr.write(
                self.style.WARNING(
                    f"Could not refresh source {source.source_id}: {error.rstrip('.')}. "
                    "The previous snapshot was retained when available."
                )
            )
        for source_file, error in result["failed_local_sources"]:
            self.stderr.write(
                self.style.WARNING(f"Skipped local source {source_file}: {error}")
            )

"""Резервная копия: python manage.py export_data [--out backup.zip] — база и загруженные файлы в одном архиве."""
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.backup import export_zip


class Command(BaseCommand):
    help = "Сохраняет все данные (база + загруженные файлы) в ZIP для переноса на другой сервер."

    def add_arguments(self, parser):
        parser.add_argument("--out", default="", help="Файл архива (по умолчанию paramount-backup-ДАТА.zip)")

    def handle(self, *args, **options):
        out = options["out"] or f"paramount-backup-{timezone.localtime():%Y-%m-%d-%H%M}.zip"
        with open(out, "wb") as f:
            m = export_zip(f)
        self.stdout.write(self.style.SUCCESS(f"Готово: {out} — записей {m['records']}, файлов {m['files']}"))

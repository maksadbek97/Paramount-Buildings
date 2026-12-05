"""Восстановление: python manage.py import_data backup.zip [--replace] — на новом сервере после установки."""
from django.core.management.base import BaseCommand, CommandError

from core.backup import import_zip


class Command(BaseCommand):
    help = "Загружает данные и файлы из архива export_data (миграции применяются сами)."

    def add_arguments(self, parser):
        parser.add_argument("archive", help="ZIP-архив резервной копии")
        parser.add_argument("--replace", action="store_true", help="Заменить данные, если база не пустая")

    def handle(self, *args, **options):
        try:
            r = import_zip(options["archive"], replace=options["replace"])
        except (ValueError, OSError) as e:
            raise CommandError(str(e))
        self.stdout.write(self.style.SUCCESS(
            f"Готово: записей {r['records']}, файлов {r['files']} (копия от {r['created'] or '—'})"))

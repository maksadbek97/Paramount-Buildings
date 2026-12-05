"""Резервная копия всей системы: база (все разделы — объекты, операции, история изменений, документы,
финансы) и загруженные файлы в одном ZIP-архиве. По архиву система поднимается на другом сервере
со всеми данными: python manage.py import_data backup.zip.
"""
import io
import json
import shutil
import tempfile
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

# Служебные таблицы Django создаются заново при migrate — переносить их не нужно
EXCLUDE = ["contenttypes", "auth.permission", "sessions", "admin.logentry"]
DATA = "data.json"
MEDIA = "media/"


def export_zip(fileobj):
    """Пишет архив в fileobj. Возвращает сводку: сколько записей и файлов."""
    with tempfile.TemporaryDirectory() as tmp:
        dump = Path(tmp) / DATA
        call_command("dumpdata", natural_foreign=True, natural_primary=True, exclude=EXCLUDE, indent=1,
                     output=str(dump), verbosity=0)
        records = json.loads(dump.read_text(encoding="utf-8"))
        counts = {}
        for r in records:
            counts[r["model"]] = counts.get(r["model"], 0) + 1
        media = Path(settings.MEDIA_ROOT)
        files = [p for p in media.rglob("*") if p.is_file()] if media.exists() else []
        manifest = {"app": "Paramount Buildings", "created": timezone.localtime().isoformat(timespec="seconds"),
                    "records": len(records), "files": len(files), "models": counts,
                    "migrations": _migrations()}
        with zipfile.ZipFile(fileobj, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
            z.write(dump, DATA)
            for p in files:
                z.write(p, MEDIA + p.relative_to(media).as_posix())
    return manifest


def _migrations():
    from django.db.migrations.recorder import MigrationRecorder
    last = {}
    for app, name in MigrationRecorder(connection).applied_migrations():
        if name > last.get(app, ""):
            last[app] = name
    return last


def is_empty():
    """В базе ещё нет рабочих данных (только то, что создают миграции)."""
    from objects.models import ConstructionObject
    from staff.models import Employee
    return not ConstructionObject.objects.exists() and not Employee.objects.exists()


def import_zip(path, replace=False):
    """Восстанавливает базу и файлы из архива. replace=True — сначала очищает текущую базу."""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if DATA not in names:
            raise ValueError("В архиве нет data.json — это не резервная копия Paramount Buildings.")
        manifest = json.loads(z.read("manifest.json")) if "manifest.json" in names else {}
        call_command("migrate", interactive=False, verbosity=0)
        if not is_empty():
            if not replace:
                raise ValueError("В базе уже есть данные. Чтобы заменить их архивом, запустите с --replace.")
        call_command("flush", interactive=False, verbosity=0)  # и данные миграций: в архиве они уже есть
        with tempfile.TemporaryDirectory() as tmp:
            dump = Path(tmp) / DATA
            dump.write_bytes(z.read(DATA))
            call_command("loaddata", str(dump), verbosity=0)
        media = Path(settings.MEDIA_ROOT)
        n = 0
        for name in names:
            if not name.startswith(MEDIA) or name.endswith("/"):
                continue
            rel = Path(name[len(MEDIA):])
            if rel.is_absolute() or ".." in rel.parts:  # защита от путей вне папки media
                continue
            target = media / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(name) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            n += 1
    return {"records": manifest.get("records"), "files": n, "created": manifest.get("created", "")}


def export_bytes():
    buf = io.BytesIO()
    manifest = export_zip(buf)
    return buf.getvalue(), manifest

"""Документ по шаблону — только бланк для заполнения: без статусов «Ожидает подписи», «Подписан и загружен»,
«Отклонён». Регистрируется загруженный подписанный файл.

Уже созданные документы: записи в Едином журнале остаются как есть. Документ с загруженным подписанным файлом
считается зарегистрированным (дата регистрации — день загрузки, если её не было), остальные — «не
зарегистрирован» (бланк ждёт подписанный файл)."""
from django.db import migrations, models


def forwards(apps, schema_editor):
    EmployeeDocument = apps.get_model("objects", "EmployeeDocument")
    for e in EmployeeDocument.objects.exclude(status="").exclude(status__in=["created", "registered"]):
        if e.signed_file:
            e.status = "registered"
            doc = e.document
            if doc and doc.number:
                fields = ["status"]
                doc.status = "registered"
                if not doc.reg_date:
                    doc.reg_date = (e.signed_at.date() if e.signed_at else doc.doc_date)
                    fields.append("reg_date")
                if e.signed_file and doc.file.name != e.signed_file.name:
                    doc.file = e.signed_file.name
                    fields.append("file")
                doc.save(update_fields=fields)
        else:
            e.status = "created"
        e.save(update_fields=["status"])


class Migration(migrations.Migration):

    dependencies = [
        ("objects", "0010_application_header"),
        ("docflow", "0006_universal_document"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="employeedocument",
            name="status",
            field=models.CharField(blank=True, choices=[("created", "Не зарегистрирован"),
                                                        ("registered", "Зарегистрирован")],
                                   max_length=10, verbose_name="Статус"),
        ),
    ]

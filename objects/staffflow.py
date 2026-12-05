"""Кадровый документ по шаблону (заявление, приказ, договор…) в карточке сотрудника.

1. «Сформировать заявление» — по утверждённому шаблону собирается бланк с данными сотрудника (PDF, Word, JPEG).
   Это только образец, по которому сотрудник пишет и подписывает документ: в Единый журнал он НЕ попадает,
   номера и статусов у него нет.
2. Загрузка подписанного файла (PDF, JPG, JPEG, PNG) — он и есть основной документ: получает регистрационный
   номер и одну запись в Едином журнале со ссылкой на файл; видно, кто и когда загрузил. Повторная загрузка
   заменяет файл в той же записи — номер не меняется, дубликата нет.
"""
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from .models import EmployeeDocument

S = EmployeeDocument.Status
MAX_MB = 20


class FlowError(Exception):
    pass


def create(*, template, worker, text, user, request, executor=None, doc_date=None):
    """Сформировать бланк по шаблону: файлы PDF, Word и JPEG в карточке сотрудника. Без номера и без записи
    в Едином журнале. Возвращает EmployeeDocument."""
    from datetime import date

    from company.models import Company
    from docflow import services
    from docflow.models import CaseFile, Document
    from docflow.views import build_template_files
    from objects.staffdocs import DOCFLOW_KIND

    kind = template.kind
    label = dict(EmployeeDocument.Kind.choices)[kind]
    company = Company.get()
    df_kind, case_index = DOCFLOW_KIND.get(kind, ("internal", "02-03"))
    doc_date = doc_date or date.today()
    obj = worker.construction_object
    title = f"{template.name}: {worker.full_name}"
    with transaction.atomic():
        # Карточка в документообороте хранит файлы бланка; номер она получит только с подписанным файлом
        doc = Document.objects.create(
            kind=df_kind, subtype=f"Кадровый документ · {label}", title=title[:255], doc_date=doc_date,
            construction_object=obj, case=CaseFile.by_index(case_index), status="draft", confidential=True,
            summary=text, counterparty=worker.full_name if df_kind == "contract" else "",
            contract_type="other" if df_kind == "contract" else "", author=executor or services.employee_of(user),
            responsible=services.employee_of(user) or executor, signer=company.director)
        services.log(doc, "create", f"Сформирован бланк по шаблону «{template.name}» для сотрудника "
                     f"{worker.full_name}, объект «{obj}». В журнал не регистрируется — регистрируется загруженный "
                     f"подписанный файл", user)
    build_template_files(doc, request, template.blank)
    doc.status = "draft"
    doc.save(update_fields=["status"])
    return EmployeeDocument.objects.create(employee=worker, kind=kind, document=doc, doc_date=doc_date,
                                           title=template.name, status=S.CREATED,
                                           created_by=user if user and user.is_authenticated else None)


def check_signed_file(f):
    name = getattr(f, "name", "") or ""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in EmployeeDocument.SIGNED_EXT:
        raise FlowError("Загрузите файл в формате PDF, JPG, JPEG или PNG.")
    if getattr(f, "size", 0) > MAX_MB * 1024 * 1024:
        raise FlowError(f"Файл больше {MAX_MB} МБ.")
    return ext


def upload_signed(edoc, f, user):
    """Подписанный файл — основной документ: сохраняется в карточке (кто и когда загрузил), получает
    регистрационный номер и запись в Едином журнале со ссылкой на файл. Возвращает рег. номер или ""
    (файл сохранён, но журнала регистрации нет)."""
    from docflow import services
    from docflow.models import DocumentFile
    ext = check_signed_file(f)
    replaced = bool(edoc.signed_file)
    data = f.read()
    edoc.signed_file.save(f"signed-{edoc.pk}.{ext}", ContentFile(data), save=False)
    edoc.signed_at, edoc.signed_by = timezone.now(), user if user and user.is_authenticated else None
    edoc.save(update_fields=["signed_file", "signed_at", "signed_by"])
    doc = edoc.document
    if not doc:
        return ""
    size = max(1, len(data) // 1024)
    version = doc.files.filter(role="signed").count() + 1
    df = DocumentFile(document=doc, name=f"Подписанный документ — {doc.title[:120]}.{ext}", role="signed",
                      version=version, author=services.employee_of(user), locked=True, size_kb=size,
                      comment="Основной документ: загруженный файл с подписью")
    df.file.save(f"signed-{doc.pk}-v{version}.{ext}", ContentFile(data), save=False)
    df.save()
    doc.file = edoc.signed_file.name  # основной файл записи в журнале — загруженный документ
    doc.save(update_fields=["file"])
    services.log(doc, "file", ("Заменил" if replaced else "Загрузил") + f" подписанный файл ({ext.upper()}, "
                 f"{size} КБ) — основной документ", user)
    try:
        number = services.register(doc, user)
    except services.ActionError:
        return ""
    doc.status = "registered"
    doc.save(update_fields=["status", "reg_date"])
    if edoc.status != S.REGISTERED:
        edoc.status = S.REGISTERED
        edoc.save(update_fields=["status"])
    return number

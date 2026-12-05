"""Жизненный цикл кадрового документа, созданного по шаблону (заявление, приказ, договор…).

1. «Создать заявление» — документ собирается по утверждённому шаблону, данные сотрудника подставлены, документ
   получает уникальный идентификатор (DOC-000123) и регистрационный номер, исходный PDF сохраняется в карточке
   документа, в Едином журнале появляется предварительная запись (статус «Создан», без даты регистрации).
2. Предпросмотр, скачивание PDF и печать — каждое действие записывается в историю; после первой печати или
   скачивания статус — «Ожидает подписи».
3. Загрузка подписанного скана (PDF, JPG, JPEG, PNG): исходный документ не меняется, скан ложится рядом,
   фиксируются дата, время и пользователь, статус — «Подписан и загружен». Запись в журнале та же.
4. Регистрация (дата регистрации — сегодня) или отклонение; любую смену статуса видно в истории.

История — события документа (docflow.DocEvent): видны и в карточке документа сотрудника, и в «Документах».
"""
from datetime import date

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from .models import EmployeeDocument

S = EmployeeDocument.Status
# статус документа сотрудника -> статус записи в документообороте
DOC_STATUS = {S.CREATED: "draft", S.AWAITING: "signing", S.SIGNED: "signed", S.REGISTERED: "registered",
              S.REJECTED: "rejected"}
MAX_MB = 20


class FlowError(Exception):
    pass


def _log(edoc, kind, text, user, old="", new="", reason=""):
    from docflow import services
    if edoc.document_id:
        services.log(edoc.document, kind, text, user, old=old, new=new, reason=reason)


def _set(edoc, status, user, reason="", note=""):
    old = edoc.status
    if old == status:
        return False
    edoc.status = status
    edoc.save(update_fields=["status"])
    doc = edoc.document
    if doc:
        doc.status = DOC_STATUS[status]
        fields = ["status"]
        if status == S.REGISTERED and not doc.reg_date:
            doc.reg_date = date.today()
            fields.append("reg_date")
        doc.save(update_fields=fields)
    _log(edoc, "status", note or f"Статус: «{S(status).label}»", user,
         old=S(old).label if old else "", new=S(status).label, reason=reason)
    if status == S.REGISTERED and doc:
        _log(edoc, "register", f"Зарегистрирован в Едином журнале под № {doc.number}, дата регистрации "
             f"{doc.reg_date:%d.%m.%Y}", user, new=doc.number)
    return True


def create(*, template, worker, text, user, request, executor=None, doc_date=None, number_preview=""):
    """Сформировать документ по шаблону: запись в документообороте с номером, исходный PDF (и Word, JPEG),
    документ в карточке сотрудника со статусом «Создан». Возвращает EmployeeDocument."""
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
        doc = Document.objects.create(
            kind=df_kind, subtype=f"Кадровый документ · {label}", title=title[:255], doc_date=doc_date,
            construction_object=obj, case=CaseFile.by_index(case_index), status="draft", confidential=True,
            summary=text, counterparty=worker.full_name if df_kind == "contract" else "",
            contract_type="other" if df_kind == "contract" else "", author=executor or services.employee_of(user),
            responsible=services.employee_of(user) or executor, signer=company.director)
        services.log(doc, "create", f"Создан по шаблону «{template.name}» в карточке сотрудника {worker.full_name}, "
                     f"объект «{obj}»", user)
        try:
            services.register(doc, user)
        except services.ActionError:
            pass
        else:  # номер занят сразу (он печатается на документе), но регистрация — после подписи
            doc.events.filter(kind="register").update(
                kind="file", text=f"Присвоен регистрационный номер № {doc.number} (журнал «{doc.journal}», "
                f"дело {doc.case.index if doc.case else '—'}) — предварительная запись в Едином журнале")
        if doc.number and number_preview and number_preview != doc.number and number_preview in text:
            doc.summary = text.replace(number_preview, doc.number)  # номер заняли, пока заполняли форму
        # Предварительная запись: номер есть, дата регистрации появится при регистрации подписанного документа
        doc.reg_date = None
        doc.save(update_fields=["summary", "reg_date"])
    build_template_files(doc, request, template.blank)
    doc.status = DOC_STATUS[S.CREATED]
    doc.save(update_fields=["status"])
    edoc = EmployeeDocument.objects.create(employee=worker, kind=kind, document=doc, doc_date=doc_date,
                                           title=template.name, status=S.CREATED,
                                           created_by=user if user and user.is_authenticated else None)
    services.log(doc, "status", f"Статус: «{S.CREATED.label}». Предварительная запись в Едином журнале, "
                 f"№ {doc.number or '—'}, идентификатор {doc.uid}", user, new=S.CREATED.label)
    return edoc


TRACK = {"view": ("download", "Открыл предпросмотр документа"),
         "pdf": ("download", "Скачал PDF документа"),
         "print": ("download", "Распечатал документ"),
         "word": ("download", "Скачал документ в Word"),
         "jpeg": ("download", "Скачал документ картинкой JPEG"),
         "signed": ("download", "Открыл подписанную копию")}


def track(edoc, action, user):
    """Печать / скачивание / просмотр — в историю. После первой печати или скачивания исходного документа
    он ушёл на подпись: «Создан» -> «Ожидает подписи»."""
    kind, text = TRACK[action]
    _log(edoc, kind, text, user)
    if action in ("pdf", "print", "word", "jpeg") and edoc.status == S.CREATED:
        _set(edoc, S.AWAITING, user, note="Документ передан на подпись сотруднику — «Ожидает подписи»")


def check_signed_file(f):
    name = getattr(f, "name", "") or ""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in EmployeeDocument.SIGNED_EXT:
        raise FlowError("Загрузите скан в формате PDF, JPG, JPEG или PNG.")
    if getattr(f, "size", 0) > MAX_MB * 1024 * 1024:
        raise FlowError(f"Файл больше {MAX_MB} МБ.")
    return ext


def upload_signed(edoc, f, user):
    """Подписанная сотрудником копия: сохраняется рядом с исходным документом (он не меняется), фиксируются дата,
    время и пользователь; статус — «Подписан и загружен». Запись в Едином журнале обновляется, новая не создаётся."""
    from docflow import services
    from docflow.models import DocumentFile
    ext = check_signed_file(f)
    if edoc.status == S.REJECTED:
        raise FlowError("Документ отклонён — сначала верните ему статус.")
    replaced = bool(edoc.signed_file)
    data = f.read()
    base = f"signed-{edoc.pk}.{ext}"
    edoc.signed_file.save(base, ContentFile(data), save=False)
    edoc.signed_at, edoc.signed_by = timezone.now(), user if user and user.is_authenticated else None
    edoc.save(update_fields=["signed_file", "signed_at", "signed_by"])
    doc = edoc.document
    if doc:
        version = (doc.files.filter(role="signed").count() or 0) + 1
        df = DocumentFile(document=doc, name=f"Подписанная копия — {doc.title[:120]}.{ext}", role="signed",
                          version=version, author=services.employee_of(user), locked=True,
                          size_kb=max(1, len(data) // 1024),
                          comment="Скан с собственноручной подписью сотрудника")
        df.file.save(f"signed-{doc.pk}-v{version}.{ext}", ContentFile(data), save=False)
        df.save()
    _log(edoc, "file", ("Заменил" if replaced else "Загрузил") + f" подписанную копию ({ext.upper()}, "
         f"{max(1, len(data) // 1024)} КБ); исходный документ не изменён", user)
    if edoc.status != S.REGISTERED:
        _set(edoc, S.SIGNED, user)
    return edoc


def set_status(edoc, status, user, reason=""):
    """Смена статуса пользователем. «Подписан и загружен» — только с подписанной копией; «Отклонён» — с причиной."""
    if status not in S.values:
        raise FlowError("Неизвестный статус.")
    if status == S.SIGNED and not edoc.signed_file:
        raise FlowError("Сначала загрузите подписанную копию — статус поменяется сам.")
    if status == S.REJECTED and not reason.strip():
        raise FlowError("Укажите причину отклонения.")
    return _set(edoc, status, user, reason=reason.strip())


def history(edoc):
    """События документа по порядку: кто и когда создал, распечатал, скачал, загрузил скан, зарегистрировал."""
    if not edoc.document_id:
        return []
    return list(edoc.document.events.order_by("at", "id"))

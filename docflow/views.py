import json
import re
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from company.models import Company, Department
from core.views import form_page
from objects.models import ConstructionObject, StaffTemplate
from staff.models import Employee

from . import blank_docx, forms, nomenclature, pdf, services
from .models import (Approval, ArchiveRecord, CaseFile, DocEvent, DocTask, Document, DocumentFile, Journal, Seal,
                     SealUsage, Template)

TABS = [("home", "Обзор", "docflow_home"), ("register", "Единый журнал", "docflow_register"),
        ("all", "Все документы", "docflow_all"),
        ("orders", "Приказы", "docflow_orders"), ("letters", "Письма", "docflow_letters"),
        ("contracts", "Договоры", "docflow_contracts"), ("tasks", "Поручения", "docflow_tasks"),
        ("cases", "Номенклатура дел", "docflow_cases"), ("journals", "Журналы", "docflow_journals"),
        ("templates", "Шаблоны", "docflow_templates"), ("seals", "Образцы подписи и печати", "docflow_seals"),
        ("archive", "Архив", "docflow_archive")]

CREATE = [("letter", "Письмо на фирменном бланке", "Генератор: текст → PDF с номером", "mail"),
          ("incoming", "Зарегистрировать входящий", "Письмо от заказчика, поставщика, госоргана", "inbox"),
          ("order", "Приказ", "Организационный, по объекту, комиссия", "stamp"),
          ("outgoing", "Исходящее письмо", "Без бланка: загрузить готовый файл", "send"),
          ("contract", "Договор", "С заказчиком, поставщиком, субподрядчиком", "contract"),
          ("internal", "Внутренний документ", "Служебная записка, протокол", "file"),
          ("universal", "Универсальный документ", "Любой текст: с бланком или без, подпись и печать — по желанию",
           "file")]

GROUPS = [("work", "В работе"), ("approval", "На согласовании"), ("signing", "На подписи"), ("draft", "Черновики"),
          ("done", "Исполнены"), ("archived", "В архиве"), ("cancelled", "Отменены")]
GROUP_OF = {"draft": "draft", "rework": "approval", "approval": "approval", "approved": "signing",
            "signing": "signing", "executed": "done", "closed": "done", "archived": "archived",
            "cancelled": "cancelled", "rejected": "cancelled"}


def group_of(status):
    return GROUP_OF.get(status, "work")


def _page(request, tab, template, ctx=None):
    ctx = ctx or {}
    return render(request, template, {"tab": tab, "tabs": TABS, "create": CREATE,
                                      "today": date.today(), **ctx})


def _docs():
    return Document.objects.select_related("construction_object", "responsible", "author", "signer", "case",
                                           "journal", "department")


def _rows(qs):
    """Строки реестра с данными для фильтров на странице."""
    rows = []
    for d in qs:
        due = "overdue" if d.overdue else ("soon" if d.due_soon else ("has" if d.days_left is not None else ""))
        rows.append({"d": d, "group": group_of(d.status), "due": due, "due_text": services.due_text(d.days_left),
                     "missing": d.missing})
    return rows


def _filters(rows):
    def uniq(pairs):
        return sorted({p for p in pairs if p[0]}, key=lambda p: p[1])
    return {
        "f_resp": uniq((str(r["d"].responsible_id or ""), str(r["d"].responsible or "")) for r in rows),
        "f_obj": uniq((str(r["d"].construction_object_id or ""), str(r["d"].construction_object or "")) for r in rows),
        "f_cp": uniq((r["d"].counterparty, r["d"].counterparty) for r in rows),
        "f_dep": uniq((str(r["d"].department_id or ""), str(r["d"].department or "")) for r in rows),
        "f_case": uniq((str(r["d"].case_id or ""), str(r["d"].case.index if r["d"].case else "")) for r in rows),
        "f_status": [(k, v) for k, v in Document.Status.choices if any(r["d"].status == k for r in rows)],
        "overdue_n": sum(r["due"] == "overdue" for r in rows),
    }


# ---------------- Обзор ----------------

@login_required
def home(request):
    today = date.today()
    obj_id = request.GET.get("object", "")  # объект из шапки: обзор только по нему
    obj = ConstructionObject.objects.filter(pk=obj_id).first() if obj_id.isdigit() else None
    docs = list(_docs().filter(construction_object=obj) if obj else _docs())
    month = [d for d in docs if d.doc_date.year == today.year and d.doc_date.month == today.month]
    by_kind = {}
    for d in docs:
        by_kind[d.kind] = by_kind.get(d.kind, 0) + 1
    kpis = [
        ("Всего документов", len(docs), f"за этот месяц {len(month)}", reverse("docflow_all"), ""),
        ("Входящие", by_kind.get("incoming", 0),
         f"новых за 7 дней {sum(1 for d in docs if d.kind == 'incoming' and d.doc_date >= today - timedelta(7))}",
         reverse("docflow_letters"), ""),
        ("Исходящие", by_kind.get("outgoing", 0),
         f"отправлено {sum(1 for d in docs if d.kind == 'outgoing' and d.sent_at)}",
         reverse("docflow_letters_out"), ""),
        ("Приказы", by_kind.get("order", 0),
         f"в исполнении {sum(1 for d in docs if d.kind == 'order' and d.status == 'execution')}",
         reverse("docflow_orders"), ""),
        ("Договоры", by_kind.get("contract", 0),
         f"действуют {sum(1 for d in docs if d.kind == 'contract' and d.status in ('execution', 'signed'))}",
         reverse("docflow_contracts"), ""),
        ("На согласовании", sum(1 for d in docs if d.status in ("approval", "rework")), "ждут решения",
         reverse("docflow_all") + "#g=approval", "warn"),
        ("На подписи", sum(1 for d in docs if d.status in ("signing", "approved")), "у директора",
         reverse("docflow_all") + "#g=signing", "violet"),
        ("Черновики", sum(1 for d in docs if d.status == "draft"), "ещё не отправлены",
         reverse("docflow_all") + "#g=draft", ""),
    ]
    overdue = [d for d in docs if d.overdue]
    soon = [d for d in docs if d.due_soon]
    expiring = [d for d in docs if d.contract_left is not None and d.contract_left <= 30]
    tasks = DocTask.objects.select_related("assignee", "document", "construction_object").exclude(
        status__in=["done", "cancelled"])
    tasks = list(tasks.filter(construction_object=obj) if obj else tasks)
    late_tasks = [t for t in tasks if t.overdue]
    attention = ([("bad", "Просрочен ответ", d.title, d, services.due_text(d.days_left)) for d in overdue]
                 + [("bad", "Поручение просрочено", t.title, t.document, services.due_text(t.days_left))
                    for t in late_tasks]
                 + [("warn", "Срок скоро", d.title, d, services.due_text(d.days_left)) for d in soon]
                 + [("warn", "Договор истекает", d.title, d,
                     f"до {d.valid_until:%d.%m.%Y}" if d.contract_left >= 0 else "истёк") for d in expiring])
    waiting = []
    for d in docs:
        if d.status in ("approval", "signing", "approved", "rework"):
            step = next((a for a in d.approvals.all() if a.decision == "pending"), None)
            waiting.append({"d": d, "step": step})
    events = DocEvent.objects.select_related("document")
    events = (events.filter(document__construction_object=obj) if obj else events)[:9]
    return _page(request, "home", "docflow/home.html", {"sel_obj": obj,
        "kpis": kpis, "attention": attention, "waiting": waiting,
        "incoming": [d for d in docs if d.kind == "incoming"][:5],
        "outgoing": [d for d in docs if d.kind == "outgoing"][:5],
        "tasks": tasks[:6], "tasks_total": len(tasks), "late_tasks": len(late_tasks), "events": events,
    })


# ---------------- Списки ----------------

KIND_CHIPS = [("order", "Приказы"), ("incoming", "Входящие"), ("outgoing", "Исходящие"), ("internal", "Внутренние"),
              ("contract", "Договоры"), ("act", "Акты"), ("universal", "Универсальные"), ("other", "Прочие")]


@login_required
def registry(request):
    rows = _rows(_docs())
    chips = [("", "Все", len(rows))] + [(k, v, sum(r["d"].kind == k for r in rows)) for k, v in KIND_CHIPS]
    return _page(request, "all", "docflow/registry.html", {
        "rows": rows, "chips": [c for c in chips if c[2] or not c[0]], "groups": GROUPS, **_filters(rows),
        "export_name": "reestr-dokumentov"})


@login_required
def orders(request):
    qs = _docs().filter(kind="order").prefetch_related("tasks")
    rows = _rows(qs)
    for r in rows:
        ts = list(r["d"].tasks.all())
        r["tasks"] = len(ts)
        r["tasks_done"] = sum(t.status == "done" for t in ts)
        r["pct"] = int(r["tasks_done"] * 100 / len(ts)) if ts else None
    return _list(request, "orders", rows, "Приказы",
                 "Административные, организационные и кадровые приказы. Приказы о приёме по сотрудникам объекта — "
                 "в объекте, вкладка «Сотрудники».",
                 "order", "Создать приказ", sub=None)


LETTER_SUBS = [("incoming", "Входящие", "docflow_letters"), ("outgoing", "Исходящие", "docflow_letters_out"),
               ("internal", "Внутренние", "docflow_letters_internal")]


@login_required
def letters(request, kind="incoming"):
    rows = _rows(_docs().filter(kind=kind).prefetch_related("recipients"))
    counts = dict(Document.objects.values_list("kind").annotate(n=Count("id")))
    sub = [(k, label, url, counts.get(k, 0)) for k, label, url in LETTER_SUBS]
    titles = {"incoming": ("Входящие письма", "Поступление → регистрация → резолюция → исполнитель → ответ → архив.",
                           "incoming", "Зарегистрировать входящий"),
              "outgoing": ("Исходящие письма", "Черновик → согласование → подпись → регистрация → отправка → "
                           "подтверждение.", "letter", "Письмо на бланке"),
              "internal": ("Внутренние документы", "Служебные записки и протоколы. У каждого адресата свой статус "
                           "ознакомления.", "internal", "Внутренний документ")}
    t, s, new, label = titles[kind]
    return _list(request, "letters", rows, t, s, new, label, sub=sub, sub_on=kind)


@login_required
def contracts(request):
    rows = _rows(_docs().filter(kind="contract").prefetch_related("contract_docs"))
    for r in rows:
        r["left"] = r["d"].contract_left
    active = [r["d"] for r in rows if r["d"].status in ("execution", "signed")]
    total = sum((d.amount or 0) for d in active)
    paid = sum((d.paid or 0) for d in active)
    stats = [("Действующих", len(active), ""), ("Сумма действующих", total, "money"),
             ("Оплачено по ним", paid, "money"), ("Остаток к оплате", total - paid, "money")]
    return _list(request, "contracts", rows, "Договоры",
                 "Контроль сроков, сумм, оплат и гарантий. Допсоглашения, акты и переписка — в карточке договора.",
                 "contract", "Создать договор", stats=stats)


def _list(request, tab, rows, title, subtitle, new_kind, new_label, sub=None, sub_on="", stats=None):
    return _page(request, tab, "docflow/list.html", {
        "rows": rows, "title": title, "subtitle": subtitle, "new_kind": new_kind, "new_label": new_label,
        "sub": sub, "sub_on": sub_on, "groups": GROUPS, "stats": stats, **_filters(rows),
        "chips": [("", "Все", len(rows))] + [(k, v, sum(r["group"] == k for r in rows)) for k, v in GROUPS
                                              if any(r["group"] == k for r in rows)],
        "export_name": tab})


@login_required
def tasks(request):
    qs = list(DocTask.objects.select_related("assignee", "controller", "author", "document", "construction_object"))
    cols = [("new", "Новые"), ("in_work", "В работе"), ("review", "На проверке"), ("done", "Выполнены")]
    norm = {"accepted": "in_work", "rework": "in_work", "cancelled": "done"}
    board = [{"key": k, "label": v, "items": [t for t in qs if norm.get(t.status, t.status) == k]} for k, v in cols]
    for c in board:
        if c["key"] == "done":
            c["items"] = c["items"][:6]
    open_ = [t for t in qs if t.open]
    stats = [("Активных", len(open_), ""), ("Просрочено", sum(t.overdue for t in open_), "bad"),
             ("Срок сегодня–3 дня", sum(1 for t in open_ if 0 <= t.days_left <= 3), "warn"),
             ("Выполнено за 30 дней", sum(1 for t in qs if t.done_at and t.done_at >= date.today() - timedelta(30)),
              "ok")]
    people = sorted({(t.assignee_id, t.assignee.full_name) for t in qs}, key=lambda p: p[1])
    return _page(request, "tasks", "docflow/tasks.html", {"board": board, "stats": stats, "people": people,
                                                          "all_tasks": qs})


@login_required
def cases(request):
    cs = list(CaseFile.objects.select_related("department", "responsible").annotate(n=Count("documents"))
              .order_by("index", "-year"))
    groups = {}
    for c in cs:
        groups.setdefault(c.section, {"name": c.section_name, "items": []})["items"].append(c)
    return _page(request, "cases", "docflow/cases.html", {
        "groups": [{"code": k, **v} for k, v in sorted(groups.items())], "total": len(cs),
        "year": date.today().year, "docs_in": sum(c.n for c in cs), "nom": nomenclature,
        "no_case": Document.objects.filter(case__isnull=True).exclude(status__in=["draft", "cancelled"]).count()})


@login_required
def journals(request):
    js = list(Journal.objects.annotate(n=Count("documents")))
    year = date.today().year
    for j in js:
        j.last = j.documents.exclude(number="").order_by("-reg_date", "-id").first()
        j.this_year = j.documents.filter(reg_date__year=year).count()
    return _page(request, "journals", "docflow/journals.html", {"journals": js})


@login_required
def unified_journal(request):
    """Единый журнал регистрации: все приказы, письма, договоры и другие документы с рег. номером — в одном месте.
    Файл может лежать где угодно (в карточке документа, в объекте, у сотрудника объекта) — отсюда его видно,
    можно открыть и скачать."""
    from objects.models import EmployeeDocument
    docs = list(Document.objects.exclude(number="").select_related("journal", "case", "construction_object",
                                                                    "responsible", "author")
                .prefetch_related("files").order_by("-created_at", "-id"))
    people = {}
    for e in EmployeeDocument.objects.filter(document__in=docs).select_related("employee"):
        people[e.document_id] = e
    rows = []
    for i, d in enumerate(docs):
        f = d.file or next((x.file for x in d.files.all() if x.file), None)
        name = (f.name.rsplit("/", 1)[-1] if f else "")
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        e = people.get(d.pk)
        signed = (e.signed_file if e and e.signed_file else
                  next((x.file for x in d.files.all() if x.role == "signed" and x.file), None))
        flow = bool(e and e.status)
        rows.append({"n": len(docs) - i, "d": d, "file": f, "ext": ext, "staff": e, "signed": signed,
                     "status": e.get_status_display() if flow else d.get_status_display(),
                     "tone": e.tone if flow else d.tone, "status_key": e.status if flow else d.status,
                     "card": (reverse("object_staff_doc", args=[e.employee.construction_object_id, e.employee_id,
                                                                e.pk]) if e else ""),
                     "resp": d.responsible or d.author,
                     "where": (reverse("object_staff_card", args=[e.employee.construction_object_id, e.employee_id])
                               if e else ""),
                     "kind": d.journal.kind if d.journal else "custom"})
    journals = [(j.kind, j.name, sum(r["d"].journal_id == j.pk for r in rows))
                for j in Journal.objects.exclude(kind="blank")]
    objs = sorted({(r["d"].construction_object_id, str(r["d"].construction_object)) for r in rows
                   if r["d"].construction_object_id}, key=lambda x: x[1])
    years = sorted({(r["d"].reg_date or r["d"].doc_date).year for r in rows}, reverse=True)
    statuses = sorted({(r["status_key"], r["status"]) for r in rows}, key=lambda x: x[1])
    return _page(request, "register", "docflow/register.html", {
        "rows": rows, "journals": [j for j in journals if j[2]], "objs": objs, "years": years, "statuses": statuses,
        "signed_n": sum(1 for r in rows if r["signed"]),
        "with_file": sum(1 for r in rows if r["file"]), "staff_n": sum(1 for r in rows if r["staff"])})


@login_required
def journal_detail(request, pk):
    j = get_object_or_404(Journal, pk=pk)
    docs = Document.objects.exclude(blank_number="") if j.kind == "blank" else j.documents.exclude(number="")
    entries = docs.select_related("responsible", "author", "signer", "construction_object", "case").order_by(
        "-blank_number" if j.kind == "blank" else "-reg_date", "-id")
    return _page(request, "journals", "docflow/journal_detail.html", {"j": j, "entries": entries,
                                                                      "journals": Journal.objects.all()})


@login_required
def templates(request):
    ts = list(Template.objects.select_related("author").annotate(n=Count("documents")))
    return _page(request, "templates", "docflow/templates.html", {
        "letterheads": [t for t in ts if t.is_letterhead], "others": [t for t in ts if not t.is_letterhead],
        "staff_templates": StaffTemplate.objects.all(),
        "company": Company.get()})


@login_required
def seals(request):
    return _page(request, "seals", "docflow/seals.html", {
        "seals": Seal.objects.select_related("owner", "issued_to").annotate(n=Count("usages")),
        "usages": SealUsage.objects.select_related("seal", "document", "employee")[:25],
        "signers": Approval.objects.filter(role="signer", decision="signed").select_related(
            "document", "employee").order_by("-decided_at")[:10],
        "can_sign": services.can_sign(request.user)})


@login_required
def archive(request):
    recs = list(ArchiveRecord.objects.select_related("document", "case", "archivist"))
    return _page(request, "archive", "docflow/archive.html", {
        "recs": recs, "years": sorted({r.archived_at.year for r in recs}, reverse=True),
        "ready": _docs().filter(status__in=["executed", "closed"]).exclude(case__isnull=True)[:8]})


# ---------------- Карточка ----------------

def download_formats(d, files=None):
    """Основной файл документа и тот же документ в Word / JPEG (если сформированы) — для одной кнопки «Скачать»:
    формат выбирается в меню по нажатию. [{url, name, label}]"""
    if not d.file:
        return []
    base = (d.number or d.uid).replace("/", "-")
    ext = d.file.name.rsplit(".", 1)[-1].lower() if "." in d.file.name else "pdf"
    out = [{"url": d.file.url, "name": f"{base}.{ext}", "label": ext.upper().replace("JPG", "JPEG")}]
    files = [f for f in (files if files is not None else d.files.all()) if f.file and f.role != "signed"]
    files.sort(key=lambda f: (-f.version, -f.id))
    for e, label in (("docx", "Word"), ("jpg", "JPEG")):
        if any(x["label"] == label for x in out):
            continue
        f = next((f for f in files if f.name.lower().endswith("." + e)), None)
        if f:
            out.append({"url": f.file.url, "name": f"{base}.{e}", "label": label})
    return out


@login_required
def detail(request, pk):
    d = get_object_or_404(_docs().select_related("contract", "parent", "template"), pk=pk)
    approvals = list(d.approvals.select_related("employee").all())
    related = []
    if d.parent:
        related.append(("Создан на основании", d.parent))
    for c in d.children.all():
        related.append(("Создан на его основании", c))
    if d.contract:
        related.append(("Договор", d.contract))
    for c in d.contract_docs.all():
        related.append(("По этому договору", c))
    for r in d.related.all():
        related.append(("Связанный документ", r))
    req = [("ID", d.uid), ("Тип", d.get_kind_display() + (f" · {d.subtype}" if d.subtype else "")),
           ("Рег. номер", d.number or "не зарегистрирован"),
           ("Дата документа", f"{d.doc_date:%d.%m.%Y}"),
           ("Дата регистрации", f"{d.reg_date:%d.%m.%Y}" if d.reg_date else "—"),
           ("Организация", Company.get().name)]
    if d.kind in ("incoming", "outgoing", "internal"):
        req.insert(5, ("Направление", d.get_direction_display()))
    if d.counterparty:
        req.append(({"incoming": "Отправитель", "outgoing": "Адресат"}.get(d.kind, "Контрагент"), d.counterparty))
    if d.sender_number:
        req.append(("Номер отправителя", d.sender_number))
    if d.channel:
        req.append(("Канал", d.get_channel_display()))
    req += [("Подразделение", str(d.department or "—")),
            ("Автор" if d.kind == "incoming" else "Исполнитель", str(d.author or "—")),
            ("Ответственный", str(d.responsible or "—"))]
    if d.signer:
        req.append(("Подписант", str(d.signer)))
    req += [("Приоритет", d.get_priority_display()),
            ("Конфиденциальность", "конфиденциально" if d.confidential else "общий доступ"),
            ("Дело", f"{d.case.index} {d.case.title}" if d.case else "не указано"),
            ("Журнал", str(d.journal or "—"))]
    if d.sent_at:
        req.append(("Отправлен", f"{d.sent_at:%d.%m.%Y}" + (" · получение подтверждено" if d.delivery_confirmed
                                                             else "")))
    money = []
    if d.kind == "contract":
        money = [("Тип договора", d.get_contract_type_display() or "—"),
                 ("Сумма", d.amount), ("Валюта", d.currency + (", с НДС" if d.vat else ", без НДС")),
                 ("Оплачено", d.paid),
                 ("Действует", f"{d.valid_from:%d.%m.%Y} – {d.valid_until:%d.%m.%Y}" if d.valid_from and d.valid_until
                  else "—"),
                 ("Гарантия до", f"{d.guarantee_until:%d.%m.%Y}" if d.guarantee_until else "—")]
    files = list(d.files.select_related("author"))
    return _page(request, "all", "docflow/detail.html", {
        "d": d, "formats": download_formats(d, files), "steps": d.steps(), "actions": d.actions(), "approvals": approvals, "related": related,
        "req": req, "money": money, "files": files, "tasks": d.tasks.select_related("assignee"),
        "recipients": d.recipients.select_related("employee"), "events": d.events.all(),
        "seal_usages": d.seal_usages.select_related("seal", "employee"),
        "archive_rec": getattr(d, "archive", None), "due_text": services.due_text(d.days_left),
        "back_tab": {"order": "docflow_orders", "incoming": "docflow_letters", "outgoing": "docflow_letters_out",
                     "internal": "docflow_letters_internal", "contract": "docflow_contracts"}.get(d.kind, "docflow_all"),
        "wa_text": f"{d.get_kind_display()} № {d.number or d.uid} от {d.doc_date:%d.%m.%Y}: {d.title}",
    })


@login_required
@require_POST
def action(request, pk):
    d = get_object_or_404(Document, pk=pk)
    code = request.POST.get("action", "")
    try:
        if code == "comment":
            text = request.POST.get("reason", "").strip()
            if text:
                services.log(d, "comment", text, request.user)
                messages.success(request, "Комментарий добавлен")
        else:
            had_number = bool(d.number)
            messages.success(request, services.apply_action(d, code, request.user, request.POST.get("reason", "")))
            d.refresh_from_db()
            if d.kind == "order" and d.number and (not had_number or code == "sign") and d.template \
                    and d.template.is_letterhead and d.template.category == "order":
                build_order_files(d, d.template, services.employee_of(request.user), request.user)
    except services.ActionError as e:
        messages.error(request, str(e))
    return redirect("docflow_detail", pk=d.pk)


# ---------------- Формы ----------------

KIND_TITLES = {"order": ("Новый приказ", "Организационный или административный приказ. После подписи — регистрация "
                                          "и поручения по пунктам."),
               "incoming": ("Регистрация входящего", "Загрузите скан, укажите отправителя и срок ответа. Номер ВХ "
                                                    "присвоится автоматически."),
               "outgoing": ("Исходящее письмо", "Если нужен готовый PDF на фирменном бланке — воспользуйтесь "
                                               "генератором писем."),
               "internal": ("Внутренний документ", "Служебная записка, протокол совещания, распоряжение."),
               "contract": ("Новый договор", "После согласования и подписи договор получит номер и станет "
                                             "действующим."),
               "universal": ("Универсальный документ", "Свободный документ с любым текстом: на фирменном бланке или "
                                                      "без него, с подписью и печатью или без. Номер, PDF и Word — "
                                                      "сразу при создании.")}


def _form(request, form_class, title, back, instance=None, subtitle="", submit="Сохранить", kwargs=None,
          success=None, extra=None):
    return form_page(request, form_class, title, success or back, instance=instance, subtitle=subtitle,
                     submit=submit, back=back, form_kwargs=kwargs, extra={"section": "docflow", **(extra or {})})


@login_required
def new(request, kind):
    if kind not in KIND_TITLES:
        raise Http404
    return create_document(request, kind)


def create_document(request, kind, *, title=None, subtitle=None, back=None, initial=None, prepare=None, after=None,
                    extra=None):
    """Форма нового документа и всё, что происходит после сохранения (номер, PDF и Word на бланке).
    Ею пользуются и другие разделы: например, приказ о приёме и трудовой договор из карточки сотрудника
    объекта — с заполненным текстом (initial), своей подготовкой (prepare) и возвратом (after)."""
    title0, sub0 = KIND_TITLES[kind]

    def build(doc):
        services.log(doc, "create", f"Создан: {doc.get_kind_display()}", request.user)
        if prepare:
            prepare(doc)
        if kind == "order":  # каждый приказ сразу получает номер по журналу приказов
            doc.stamp = stamp_from_post(request.POST)  # подпись и печать: что ставить при подписании и где
            doc.save(update_fields=["stamp"])
            services.register(doc, request.user)
        if kind == "universal":
            build_universal(doc, request)
            return
        blank = order_blank() if kind == "order" and not doc.file else None
        if blank:
            build_order_files(doc, blank, services.employee_of(request.user), request.user)
        elif doc.file:
            DocumentFile.objects.create(document=doc, file=doc.file.name, name=doc.file.name.rsplit("/", 1)[-1],
                                        role="original" if kind == "incoming" else "working",
                                        author=services.employee_of(request.user))
        if doc.signer and not doc.approvals.exists():
            Approval.objects.create(document=doc, step=9, role="signer", employee=doc.signer)

    def done(doc):
        build(doc)
        return (after(doc) if after else None) or reverse("docflow_detail", args=[doc.pk])

    form_class = forms.DocumentForm
    if initial:
        class Prefilled(forms.DocumentForm):
            def __init__(self, *a, **kw):
                kw["initial"] = {**initial, **(kw.get("initial") or {})}
                super().__init__(*a, **kw)
        form_class = Prefilled
    ctx = {"blank_data": blank_data(Company.get(), kind, request.user)} if kind in ("order", "universal") else {}
    return _form(request, form_class, title or title0, back or reverse("docflow_home"), subtitle=subtitle or sub0,
                 submit="Зарегистрировать" if kind == "incoming" else "Создать",
                 kwargs={"kind": kind, "executor": services.employee_of(request.user)}, success=done,
                 extra={**ctx, **(extra or {})})


@login_required
def edit(request, pk):
    d = get_object_or_404(Document, pk=pk)
    if d.is_locked and not request.user.is_superuser:
        messages.error(request, "Документ подписан или зарегистрирован — изменить можно только через новую версию.")
        return redirect("docflow_detail", pk=pk)
    return _form(request, forms.DocumentForm, f"{d.get_kind_display()}: изменение",
                 reverse("docflow_detail", args=[pk]), instance=d, kwargs={"kind": d.kind},
                 subtitle="Изменения попадут в историю документа.")


@login_required
def task_new(request):
    def done(t):
        if not t.number:
            t.number = f"П-{date.today():%Y}-{t.pk:04d}"
            t.author = t.author or services.employee_of(request.user)
            t.save(update_fields=["number", "author"])
        if t.document:
            services.log(t.document, "assign", f"Поручение {t.number}: {t.assignee}", request.user)
        return reverse("docflow_tasks")
    return _form(request, forms.TaskForm, "Новое поручение", reverse("docflow_tasks"), submit="Поручить",
                 subtitle="Исполнитель и срок обязательны. Напоминания придут до срока, в срок и при просрочке.",
                 success=done)


@login_required
@require_POST
def task_act(request, pk):
    t = get_object_or_404(DocTask, pk=pk)
    act = request.POST.get("act")
    if act == "postpone":
        reason, new_due = request.POST.get("reason", "").strip(), request.POST.get("due", "")
        if not reason or not new_due:
            messages.error(request, "Для переноса срока нужны новая дата и причина.")
        else:
            old = t.due
            t.due, t.postpone_reason = date.fromisoformat(new_due), reason[:255]
            t.save()
            if t.document:
                services.log(t.document, "deadline", f"Перенесён срок поручения {t.number}", request.user,
                             old=f"{old:%d.%m.%Y}", new=f"{t.due:%d.%m.%Y}", reason=reason)
            messages.success(request, "Срок перенесён")
    elif act == "rework" and t.status == "review":
        t.status = "rework"
        t.save()
        messages.success(request, "Возвращено на доработку")
    elif t.status in DocTask.NEXT:
        t.status = DocTask.NEXT[t.status][0]
        if t.status == "done":
            t.done_at = date.today()
        t.save()
        messages.success(request, f"Поручение: {t.get_status_display().lower()}")
    return redirect(request.POST.get("next") or "docflow_tasks")


def _simple(form_class, model, title_new, title_edit, back_name, subtitle=""):
    @login_required
    def view(request, pk=None):
        inst = get_object_or_404(model, pk=pk) if pk else None
        return _form(request, form_class, title_edit if inst else title_new, reverse(back_name), instance=inst,
                     subtitle=subtitle)
    return view


case_form = _simple(forms.CaseForm, CaseFile, "Новое дело", "Дело номенклатуры", "docflow_cases",
                    "Уничтожение дел — только по утверждённому акту и со специальными правами.")
journal_form = _simple(forms.JournalForm, Journal, "Новый журнал регистрации", "Журнал регистрации",
                       "docflow_journals", "Зарегистрированные записи нельзя удалить; исправления — с причиной.")
template_form = _simple(forms.TemplateForm, Template, "Новый шаблон", "Шаблон", "docflow_templates",
                        "Загрузите бланк DOCX или PDF и укажите, где подпись и печать.")
_staff_template_view = _simple(
    forms.StaffTemplateForm, StaffTemplate, "Новый шаблон кадрового документа", "Шаблон кадрового документа",
    "docflow_templates", "Текст с полями {{так}}: в карточке сотрудника заполняют только поля, текст собирается сам. "
    "Изменения сразу действуют для всех новых документов; уже созданные документы не меняются.")


@login_required
def staff_template_form(request, pk=None):
    """Шаблон кадрового документа правит только администратор (или тот, кому дано право)."""
    if not (request.user.is_superuser or request.user.has_perm("objects.change_stafftemplate")):
        messages.error(request, "Изменять шаблоны кадровых документов может только администратор.")
        return redirect("docflow_templates")
    return _staff_template_view(request, pk=pk)


seal_form = _simple(forms.SealForm, Seal, "Новый образец подписи или печати", "Образец подписи или печати",
                    "docflow_seals", "Загрузите PNG с прозрачным фоном — система сама поставит его на фирменный "
                    "бланк. Каждое использование фиксируется в журнале печатей.")


# ---------------- Генератор писем на бланке (ТЗ п. 35) ----------------

SIGN_CHOICES = [("both", "Да, подпись и печать"), ("sign", "Только подпись"), ("seal", "Только печать"),
                ("none", "Без подписи и печати")]


def _generator_ctx(request):
    company = Company.get()
    out_j = Journal.objects.filter(kind="outgoing", is_active=True).first()
    out_case = CaseFile.default_for("outgoing")
    director = company.director
    signers = [e for e in Employee.objects.filter(is_active=True, in_staff=True, position__name__in=[
        "Директор", "Заместитель директора"]).select_related("position")]
    last = Document.objects.filter(kind="outgoing", template__isnull=False).exclude(file="").order_by("-id").first()
    return {
        "company": company, "letterheads": Template.objects.filter(is_letterhead=True, is_active=True, category="letter").order_by(
            "name", "-version"),
        "signers": signers, "director": director,
        "seals": Seal.objects.filter(kind="seal", is_active=True),
        "objects": ConstructionObject.objects.exclude(status="archive").order_by("name"),
        "contracts_list": Document.objects.filter(kind="contract").exclude(status="cancelled"),
        "incoming_list": Document.objects.filter(kind="incoming").order_by("-doc_date")[:20],
        "addressees": sorted(set(Document.objects.exclude(counterparty="").values_list("counterparty", flat=True))),
        "next_number": out_j.example_for(out_case) if out_j else "",
        "cases_list": CaseFile.objects.exclude(status="archived").order_by("index", "-year"),
        "out_case": out_case,
        "letter_types": [(t, idx) for t, idx in nomenclature.LETTER_TYPES],
        "sign_choices": SIGN_CHOICES, "can_sign": services.can_sign(request.user),
        "can_seal": request.user.is_superuser or request.user.has_perm("docflow.use_seal"),
        "sample": last, "me": services.employee_of(request.user), "people": forms.staff_qs(),
        "today_text": f"{date.today():%d.%m.%Y}",
        "blank_data": blank_data(company, "letter", request.user),
    }


def short_name(emp):
    """Балтаев Н. Ш. — фамилия и инициалы."""
    if not emp:
        return ""
    parts = emp.full_name.split()
    return parts[0] + (" " + " ".join(p[0] + "." for p in parts[1:3]) if len(parts) > 1 else "")


def _blank_bytes(template):
    """Файл бланка DOCX (шапка, логотип, водяной знак) или None."""
    if not template or not template.file or not template.is_docx:
        return None
    try:
        with template.file.open("rb") as f:
            return f.read()
    except (OSError, ValueError):
        return None


def _attach(doc, content, filename, name, author, comment, role="working"):
    f = DocumentFile(document=doc, name=name, role=role, author=author, comment=comment,
                     version=doc.files.filter(name=name).count() + 1, size_kb=max(1, len(content) // 1024))
    f.file.save(filename, ContentFile(content), save=False)
    f.save()
    return f


def order_text(summary):
    """Текст приказа из поля «Содержание»: преамбула (основание) и пункты «1. …»."""
    basis, points = [], []
    for line in (x.strip() for x in (summary or "").split("\n")):
        if not line or line.rstrip(":").upper() in ("ПРИКАЗЫВАЮ", "БҰЙЫРАМЫН"):
            continue
        m = re.match(r"^\d+[.)]\s*(.+)$", line)
        if m:
            points.append(m.group(1))
        elif points:
            points.append(line)
        else:
            basis.append(line)
    if not points:
        basis, points = [], basis
    return " ".join(basis), points


def order_blank():
    return Template.objects.filter(is_letterhead=True, is_active=True, category="order").order_by("-version").first()


def letter_blank():
    """Фирменный бланк письма (DOCX): на нём собирается и универсальный документ."""
    return Template.objects.filter(is_letterhead=True, is_active=True, category="letter").order_by("-version").first()


def letter_signer(signer):
    """Подпись под письмом и универсальным документом: (должность, «Балтаев Н. Ш.»)."""
    return (signer.position.name if signer and signer.position else "Директор"), short_name(signer)


def order_signer(signer):
    """Подпись под приказом: (должность, «Н.Балтаев»)."""
    position = signer.position.name if signer and signer.position else "Директор"
    initials = ""
    if signer:
        parts = signer.full_name.split()
        initials = " ".join(p[0] + "." for p in parts[1:2]) + parts[0] if len(parts) > 1 else parts[0]
    return position, initials


def stamp_from_post(post, sign_default=True, seal_default=True):
    """Подпись и печать из формы: что ставить и где (поле marks — JSON из предпросмотра, static/blank.js)."""
    try:
        raw = json.loads(post.get("marks") or "{}")
    except ValueError:
        raw = {}
    boxes = {k: [round(float(v), 1) for v in pdf.mark_box(raw, k)] for k in ("seal", "sign")
             if pdf.mark_box(raw, k)} if isinstance(raw, dict) else {}
    explicit = "stamp_form" in post  # форма с галочками: нет галочки — значит «не ставить»

    def flag(name, default):
        return post.get(name, "" if explicit else ("1" if default else "")) not in ("", "0", "off", "false")
    return {"sign": flag("use_sign", sign_default), "seal": flag("use_seal", seal_default), "boxes": boxes}


def blank_data(company, kind, user=None):
    """Данные для предпросмотра, PDF и DOCX в браузере (static/blank.js): шапка бланка, файл бланка,
    исполнитель и подписанты. Браузер собирает документ из того, что ввёл человек, — без сервера."""
    me = services.employee_of(user) if user else None
    data = {"kind": kind, "header": pdf.letterhead_columns(company), "company": company.name,
            "bin": company.bin or "", "executor": short_name(me), "executor_phone": (me.phone if me else "") or "",
            "blank_number": services.blank_journal().example}  # предварительно: номер расходуется при создании
    # Образцы подписи и печати (PNG) — их ставит на бланк и браузер (предпросмотр, PDF, Word)
    # Нет загруженного образца — утверждённые файлы компании из static/img/blank (печать и подпись директора)
    signs = {str(e.pk): static("img/blank/" + services.bundled_sign_file(e))
             for e in Employee.objects.filter(is_active=True) if services.bundled_sign_file(e)}
    signs.update({str(s.owner_id): s.image.url for s in Seal.objects.filter(
        kind="signature", is_active=True, owner__isnull=False).exclude(image="").order_by("image_updated_at", "id")})
    data["sign_images"] = [[k, v] for k, v in signs.items()]
    main_seal = services.seal_sample()
    data["seal_images"] = [[str(s.pk), s.image.url] for s in Seal.objects.filter(kind="seal", is_active=True)
                           .exclude(image="")]
    data["seal_default"] = main_seal.image.url if main_seal else static("img/blank/" + services.BUNDLED_SEAL)
    # Исполнитель документа: кого можно выбрать — «Исп: Фамилия И. О.» и телефон внизу листа
    data["executor_id"] = str(me.pk) if me else ""
    data["people"] = {str(e.pk): [short_name(e), e.phone or ""] for e in forms.staff_qs()}
    if kind == "universal":
        j = Journal.objects.filter(kind="internal", is_active=True).first()
        data["number"] = j.example_for(CaseFile.default_for("universal")) if j else ""
        tpl = letter_blank()
        data["docx"] = tpl.file.url if tpl and tpl.file and tpl.is_docx else ""
        data["director"] = letter_signer(company.director)
        data["director_id"] = str(company.director_id or "")
        data["signers"] = {str(e.pk): letter_signer(e) for e in Employee.objects.filter(is_active=True)
                           .select_related("position")}
    if kind == "order":
        j = Journal.objects.filter(kind="order", is_active=True).first()
        data["number"] = j.example_for(CaseFile.default_for("order")) if j else ""
        tpl = order_blank()
        data["docx"] = tpl.file.url if tpl and tpl.file and tpl.is_docx else ""
        data["director"] = order_signer(company.director)
        data["director_id"] = str(company.director_id or "")
        data["signers"] = {str(e.pk): order_signer(e) for e in Employee.objects.filter(is_active=True)
                           .select_related("position")}
    return data


def build_order_files(doc, template, author=None, user=None):
    """Приказ на фирменном бланке: PDF (основной файл) и DOCX для правки в Word."""
    company = Company.get()
    position, initials = order_signer(doc.signer or company.director)
    basis, points = order_text(doc.summary)
    dt = f"{doc.doc_date:%d.%m.%Y}" if doc.doc_date else ""
    services.assign_blank_number(doc, user)
    # Подпись и печать ставятся, когда приказ подписан: образцы (PNG) из «Образцов подписи и печати»
    # (или утверждённые файлы компании) — то, что выбрали при создании, и там, куда поставили в предпросмотре
    signed = doc.approvals.filter(role="signer", decision="signed").exists()
    stamp = doc.stamp or {}
    use_sign, use_seal = signed and stamp.get("sign", True), signed and stamp.get("seal", True)
    signer = doc.signer or company.director
    sign_s = services.signature_sample(signer) if use_sign else None
    seal_s = services.seal_sample() if use_seal else None
    sign_png = services.sign_png(signer, sign_s) if use_sign else None
    seal_png = services.seal_png(seal_s) if use_seal else None
    boxes = stamp.get("boxes") or None
    content = pdf.order_pdf(company, doc.number, dt, doc.title, basis, points, position, initials, sign=use_sign,
                            seal=use_seal, sign_img=sign_png, seal_img=seal_png, blank_number=doc.blank_number,
                            boxes=boxes)
    doc.file.save(f"prikaz-{doc.pk}.pdf", ContentFile(content), save=False)
    doc.template = template
    doc.save(update_fields=["file", "template"])
    _attach(doc, content, f"prikaz-{doc.pk}-v.pdf", f"Приказ — {doc.title[:60]}.pdf", author,
            f"Сформирован на бланке «{template.name}»")
    blank = _blank_bytes(template)
    if blank:
        docx = blank_docx.order_docx(blank, number=doc.number, date_text=dt, title=doc.title, basis=basis,
                                     points=points, signer_pos=position, signer_name=initials, sign_png=sign_png,
                                     seal_png=seal_png, blank_number=doc.blank_number, boxes=boxes)
        _attach(doc, docx, f"prikaz-{doc.pk}.docx", f"Приказ — {doc.title[:60]}.docx", author,
                "Тот же приказ в Word на бланке — для правки и печати")
    for sample in (sign_s, seal_s):
        if sample:
            SealUsage.objects.create(seal=sample, document=doc, employee=author, action="use",
                                     purpose=f"Приказ {doc.number or doc.title[:60]}")
    services.log(doc, "create", f"Приказ оформлен на бланке «{template.name}» v{template.version}"
                 f" (бланк № {doc.blank_number})", user)


def build_universal(doc, request):
    """Универсальный документ: номер по журналу внутренних, PDF и DOCX — на фирменном бланке или на чистом листе,
    с подписью и печатью, если их выбрали (и у пользователя есть право)."""
    user, company = request.user, Company.get()
    stamp = stamp_from_post(request.POST)
    use_blank = (doc.stamp or {}).get("blank", True)
    if stamp["sign"] and not services.can_sign(user):
        stamp["sign"] = False
        messages.warning(request, "Подпись не поставлена: у вас нет права подписывать документы.")
    if stamp["seal"] and not (user.is_superuser or user.has_perm("docflow.use_seal")):
        stamp["seal"] = False
        messages.warning(request, "Печать не поставлена: у вас нет права ставить печать.")
    doc.stamp = {**stamp, "blank": use_blank}
    doc.save(update_fields=["stamp"])
    services.register(doc, user)
    signer = doc.signer or company.director
    if not doc.signer and signer:
        doc.signer = signer
        doc.save(update_fields=["signer"])
    template = letter_blank() if use_blank else None
    if use_blank:
        services.assign_blank_number(doc, user)
    sign_s = services.signature_sample(signer) if stamp["sign"] else None
    seal_s = services.seal_sample() if stamp["seal"] else None
    sign_png = services.sign_png(signer, sign_s) if stamp["sign"] else None
    seal_png = services.seal_png(seal_s) if stamp["seal"] else None
    position, name = letter_signer(signer)
    executor = doc.author
    paras = [p.strip() for p in (doc.summary or "").split("\n") if p.strip()]
    dt = f"{doc.doc_date:%d.%m.%Y}" if doc.doc_date else ""
    common = dict(number=doc.number, addressee=doc.counterparty, subject=doc.title, paragraphs=paras,
                  signer_pos=position, signer_name=name, executor=short_name(executor),
                  executor_phone=(executor.phone if executor else "") or "", blank_number=doc.blank_number,
                  boxes=stamp["boxes"] or None, letterhead=use_blank)
    content = pdf.letter_pdf(company, date_text=dt, sign=stamp["sign"], seal=stamp["seal"], sign_img=sign_png,
                             seal_img=seal_png, **common)
    doc.file.save(f"doc-{doc.pk}.pdf", ContentFile(content), save=False)
    doc.template = template
    doc.status = "signed" if stamp["sign"] else "registered"
    doc.save(update_fields=["file", "template", "status"])
    author = services.employee_of(user)
    _attach(doc, content, f"doc-{doc.pk}-v.pdf", f"{doc.title[:60]}.pdf", author,
            "Сформирован на фирменном бланке" if use_blank else "Сформирован без бланка", role="original")
    blank = _blank_bytes(letter_blank())
    if blank:
        docx = blank_docx.letter_docx(blank, date_text=dt, sign_png=sign_png, seal_png=seal_png, **common)
        _attach(doc, docx, f"doc-{doc.pk}.docx", f"{doc.title[:60]}.docx", author,
                "Тот же документ в Word — для правки и печати")
    if stamp["sign"] and signer:
        Approval.objects.create(document=doc, step=1, role="signer", employee=signer, decision="signed",
                                method="Изображение подписи на документе", decided_at=timezone.now())
    for sample in (sign_s, seal_s):
        if sample:
            SealUsage.objects.create(seal=sample, document=doc, employee=author, action="use",
                                     purpose=f"Универсальный документ {doc.number}")
    what = " и ".join(x for x, on in (("подпись", stamp["sign"]), ("печать", stamp["seal"])) if on) or \
        "без подписи и печати"
    services.log(doc, "create", f"Оформлен {'на фирменном бланке № ' + doc.blank_number if use_blank else 'без бланка'}"
                 f", {what}; исполнитель: {executor or '—'}", user)


def build_template_files(doc, request, blank="order"):
    """Кадровый документ по шаблону (из карточки сотрудника): текст — doc.summary, строки как в шаблоне.
    PDF (основной файл), Word и JPEG — на фирменном бланке приказа / письма или на чистом листе;
    подпись и печать — если выбраны и у пользователя есть право (как у универсального документа)."""
    user, company = request.user, Company.get()
    stamp = stamp_from_post(request.POST)
    if stamp["sign"] and not services.can_sign(user):
        stamp["sign"] = False
        messages.warning(request, "Подпись не поставлена: у вас нет права подписывать документы.")
    if stamp["seal"] and not (user.is_superuser or user.has_perm("docflow.use_seal")):
        stamp["seal"] = False
        messages.warning(request, "Печать не поставлена: у вас нет права ставить печать.")
    use_blank = blank != "plain"
    doc.stamp = {**stamp, "blank": use_blank, "layout": "template"}
    doc.save(update_fields=["stamp"])
    signer = doc.signer or company.director
    template = (order_blank() if blank == "order" else letter_blank()) or letter_blank() or order_blank()
    if use_blank:
        services.assign_blank_number(doc, user)
    sign_s = services.signature_sample(signer) if stamp["sign"] else None
    seal_s = services.seal_sample() if stamp["seal"] else None
    sign_png = services.sign_png(signer, sign_s) if stamp["sign"] else None
    seal_png = services.seal_png(seal_s) if stamp["seal"] else None
    executor = doc.author
    common = dict(sign_png=sign_png, seal_png=seal_png, blank_number=doc.blank_number if use_blank else "",
                  boxes=stamp["boxes"] or None, letterhead=use_blank, executor=short_name(executor),
                  executor_phone=(executor.phone if executor else "") or "")
    pdf_kw = dict(common, sign=stamp["sign"], seal=stamp["seal"], sign_img=sign_png, seal_img=seal_png)
    pdf_kw.pop("sign_png"), pdf_kw.pop("seal_png")
    content = pdf.template_pdf(company, doc.summary, **pdf_kw)
    doc.file.save(f"kadr-{doc.pk}.pdf", ContentFile(content), save=False)
    doc.template = template if use_blank else None
    doc.status = "signed" if stamp["sign"] else "registered"
    doc.save(update_fields=["file", "template", "status"])
    author = services.employee_of(user)
    name = doc.title[:60].replace("/", "-")
    _attach(doc, content, f"kadr-{doc.pk}-v.pdf", f"{name}.pdf", author,
            "Сформирован по шаблону" + (" на фирменном бланке" if use_blank else " без бланка"), role="original")
    blank_bytes = _blank_bytes(template)
    if blank_bytes:
        docx = blank_docx.template_docx(blank_bytes, text=doc.summary, keep_anchored=template.category == "letter",
                                        **common)
        _attach(doc, docx, f"kadr-{doc.pk}.docx", f"{name}.docx", author, "Тот же документ в Word — для правки")
    jpg = pdf.template_jpeg(company, doc.summary, **pdf_kw)
    _attach(doc, jpg, f"kadr-{doc.pk}.jpg", f"{name}.jpg", author, "Тот же документ картинкой JPEG")
    if stamp["sign"] and signer:
        Approval.objects.create(document=doc, step=1, role="signer", employee=signer, decision="signed",
                                method="Изображение подписи на документе", decided_at=timezone.now())
    for sample in (sign_s, seal_s):
        if sample:
            SealUsage.objects.create(seal=sample, document=doc, employee=author, action="use",
                                     purpose=f"{doc.title[:80]} № {doc.number}")
    what = " и ".join(x for x, on in (("подпись", stamp["sign"]), ("печать", stamp["seal"])) if on) or \
        "без подписи и печати"
    services.log(doc, "create", f"Сформирован по шаблону {'на фирменном бланке № ' + doc.blank_number if use_blank else 'без бланка'}"
                 f", {what}; исполнитель: {short_name(executor) or '—'}", user)


def build_letter(company, *, template, addressee, subject, body, signer, sign_mode, seal, obj=None, contract=None,
                 parent=None, attachments=(), author=None, user=None, when=None, channel="email", status="registered",
                 case=None, boxes=None):
    """Создаёт исходящее письмо: номер по журналу, PDF на бланке, запись в журнале, история и журнал печатей."""
    when = when or date.today()
    if sign_mode in ("sign", "both") and template.sign_rule == "none":
        sign_mode = "none"
    doc = Document.objects.create(
        kind="outgoing", direction="out", title=subject, doc_date=when, counterparty=addressee,
        construction_object=obj, contract=contract, parent=parent, author=author, responsible=author, signer=signer,
        summary=body, template=template, channel=channel, status="draft",
        case=case or CaseFile.default_for("outgoing"),
        department=author.department if author else None)
    services.log(doc, "create", f"Создано в генераторе на бланке «{template.name}» v{template.version}", user,
                 by=None if user else (author.full_name if author else "система"))
    services.register(doc, user)
    doc.reg_date = when
    use_sign, use_seal = sign_mode in ("sign", "both"), sign_mode in ("seal", "both")
    paras = [p.strip() for p in body.split("\n") if p.strip()]
    position = signer.position.name if signer and signer.position else "Директор"
    short = ""
    if signer:
        parts = signer.full_name.split()
        short = parts[0] + (" " + " ".join(p[0] + "." for p in parts[1:3]) if len(parts) > 1 else "")
    executor, phone = (short_name(author), author.phone) if author else ("", "")
    services.assign_blank_number(doc, user)
    # Образцы (PNG) из «Образцов подписи и печати»; нет образца — условный рисунок
    sign_s = services.signature_sample(signer) if use_sign else None
    seal_s = services.seal_sample(seal) if use_seal and seal else None
    sign_png = services.sign_png(signer, sign_s) if use_sign else None
    seal_png = services.seal_png(seal_s) if use_seal and seal else None
    doc.stamp = {"sign": use_sign, "seal": use_seal and bool(seal), "boxes": boxes or {}}
    content = pdf.letter_pdf(company, doc.number, f"{when:%d.%m.%Y}", addressee, subject, paras, position, short,
                             sign=use_sign, seal=use_seal and bool(seal), attachments=attachments,
                             executor=executor, executor_phone=phone, sign_img=sign_png, seal_img=seal_png,
                             blank_number=doc.blank_number, boxes=boxes)
    doc.file.save(f"ishod-{doc.pk}.pdf", ContentFile(content), save=False)
    doc.status = status
    doc.save()
    DocumentFile.objects.create(document=doc, file=doc.file.name, name=f"Письмо {doc.number}.pdf", role="original",
                                author=author, comment="Финальный PDF, сформирован на бланке", locked=True,
                                size_kb=len(content) // 1024)
    blank = _blank_bytes(template)
    if blank:
        docx = blank_docx.letter_docx(blank, number=doc.number, date_text=f"{when:%d.%m.%Y}", addressee=addressee,
                                      subject=subject, paragraphs=paras, signer_pos=position, signer_name=short,
                                      attachments=attachments, executor=executor, executor_phone=phone,
                                      sign_png=sign_png, seal_png=seal_png, blank_number=doc.blank_number,
                                      boxes=boxes)
        _attach(doc, docx, f"ishod-{doc.pk}.docx", f"Письмо {doc.number}.docx", author,
                "Тот же текст в Word на бланке — для правки и печати", role="working")
    if signer:
        Approval.objects.create(document=doc, step=1, role="signer", employee=signer, decision="signed",
                                method="Изображение подписи на бланке" if use_sign else "Собственноручно",
                                decided_at=timezone.now())
    labels = dict(SIGN_CHOICES)
    services.log(doc, "sign", f"Подпись и печать: {labels.get(sign_mode, sign_mode).lower()}", user,
                 by=None if user else (author.full_name if author else ""))
    for s, used in ((seal_s or seal, use_seal), (sign_s, use_sign)):
        if s and used:
            SealUsage.objects.create(seal=s, document=doc, employee=author, action="use",
                                     purpose=f"Исходящее письмо {doc.number}")
            services.log(doc, "seal", f"Проставлен{'а печать' if s.kind == 'seal' else ' образ подписи'} «{s.name}»",
                         user, by=None if user else (author.full_name if author else ""))
    return doc


@login_required
def letter(request):
    ctx = _generator_ctx(request)
    if request.method == "POST":
        p = request.POST
        errors = []
        tpl = Template.objects.filter(pk=p.get("template") or 0, is_letterhead=True, category="letter").first()
        if not tpl:
            errors.append("Выберите фирменный бланк.")
        for field, label in (("subject", "тему"), ("body", "текст письма")):  # адресат — необязательно
            if not p.get(field, "").strip():
                errors.append(f"Укажите {label}.")
        sign_mode = p.get("sign_mode", "")
        if sign_mode not in dict(SIGN_CHOICES):
            errors.append("Ответьте на вопрос «Добавить подпись и печать на документ?».")
        if sign_mode in ("sign", "both") and not ctx["can_sign"]:
            errors.append("У вас нет права ставить подпись.")
        if sign_mode in ("seal", "both") and not ctx["can_seal"]:
            errors.append("У вас нет права ставить печать.")
        if errors:
            for e in errors:
                messages.error(request, e)
            return render(request, "docflow/letter.html", {**ctx, "tab": "letters", "tabs": TABS, "post": p})
        signer = Employee.objects.filter(pk=p.get("signer") or 0).first() or ctx["director"]
        doc = build_letter(
            ctx["company"], template=tpl, addressee=p.get("addressee", "").strip(), subject=p["subject"].strip(),
            body=p["body"], signer=signer, sign_mode=sign_mode,
            seal=Seal.objects.filter(pk=p.get("seal") or 0).first(),
            obj=ConstructionObject.objects.filter(pk=p.get("object") or 0).first(),
            contract=Document.objects.filter(pk=p.get("contract") or 0, kind="contract").first(),
            parent=Document.objects.filter(pk=p.get("parent") or 0).first(),
            attachments=[a.strip() for a in p.get("attachments", "").split("\n") if a.strip()],
            author=forms.staff_qs().filter(pk=p.get("executor") or 0).first() or services.employee_of(request.user),
            user=request.user,
            case=CaseFile.objects.filter(pk=p.get("case") or 0).exclude(status="archived").first()
            or CaseFile.for_letter_type(p.get("letter_type")),
            boxes=stamp_from_post(p)["boxes"])
        messages.success(request, f"Письмо сформировано и зарегистрировано: № {doc.number} от {doc.reg_date:%d.%m.%Y}")
        return redirect(reverse("docflow_detail", args=[doc.pk]) + "?done=1")
    return render(request, "docflow/letter.html", {**ctx, "tab": "letters", "tabs": TABS})

"""Карточка объекта (ТЗ модуля «Объект», пп. 6–25): верхняя панель, вкладки и формы внутри объекта.

Объект — центр системы: всё, что создаётся во вкладках, хранится один раз и сразу видно
в общих разделах. Вкладки «Документы», «Фото», «Согласования» и «История» ничего не дублируют —
они собирают записи из основных сущностей.
"""
from datetime import date, timedelta
from decimal import Decimal

from django import forms as djforms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from contracts.forms import ContractForm, PaymentForm, WorkLogForm
from contracts.models import Assignment, Payment, WorkContract, WorkLog, summary
from objects.forms import MediaForm, SafetyForm, TransportForm
from objects.models import (ConstructionObject, EmployeeDocument, ObjectDocument, ObjectSafetyDoc, SafetyRecord,
                            SiteEmployee, TransportRequest)
from objects.staffdocs import EmployeeDocumentForm, SafetyDocForm, SiteEmployeeForm
from quality.forms import DailyReportForm, RemarkForm
from quality.models import Remark
from staff.models import Task
from warehouse.forms import PurchaseRequestForm
from warehouse.models import PurchaseRequest, StockMovement

from . import alerts
from .forms import StockMovementForm, StyledMixin, TaskForm, TransactionForm
from .models import AuditLog
from .views import form_page

ZERO = Decimal(0)

# ключ, название, иконка, показывать в основной строке на ПК
TABS = [
    ("overview", "Общая информация", "home", True),
    ("work", "Работы и объёмы", "contract", True),
    ("budget", "Бюджет", "wallet", True),
    ("purchases", "Закупки", "cash", True),
    ("materials", "Материалы и склад", "box", True),
    ("money", "Финансы", "wallet", True),
    ("tasks", "Задачи", "task", True),
    ("docs", "Документы", "file", True),
    ("staff", "Сотрудники", "users", True),
    ("people", "Бригады и выходы", "users", False),
    ("transport", "Транспорт и техника", "truck", False),
    ("reports", "Ежедневные отчёты", "clipboard", False),
    ("photos", "Фото и видео", "camera", False),
    ("remarks", "Качество и дефекты", "flag", False),
    ("safety", "Охрана труда", "shield", False),
    ("approvals", "Согласования", "check", False),
    ("history", "История", "history", False),
    ("closing", "Закрытие объекта", "lock", False),
]
SHORT = {"work": "Работы", "materials": "Склад", "overview": "Обзор"}  # короткие подписи в строке вкладок на ПК
TAB_NAMES = {t[0] for t in TABS} | {"output"}  # «output» — старый адрес выработки, открывает «Работы и объёмы»


def tab_url(obj, tab="overview"):
    if tab == "overview":
        return reverse("object_detail", args=[obj.pk])
    return reverse("object_tab", args=[obj.pk, tab])


def _perms(user):
    from objects.views import can_close, can_edit
    return {"can_edit": can_edit(user), "can_close": can_close(user)}


@login_required
def object_detail(request, pk, tab="overview"):
    if tab not in TAB_NAMES:
        raise Http404
    if tab == "output":
        tab = "work"
    obj = get_object_or_404(ConstructionObject.objects.select_related(
        "client", "manager", "foreman", "pto", "responsible", "general_contractor"), pk=pk)
    contracts = list(obj.contracts.prefetch_related("assignments__crew", "assignments__employee"))
    tabs = [{"key": k, "label": label, "short": SHORT.get(k, label), "icon": ic, "main": main, "url": tab_url(obj, k)}
            for k, label, ic, main in TABS]
    ctx = {"obj": obj, "cur_obj": obj, "tab": tab, "tabs": tabs, "contracts": contracts, "s": summary(contracts),
           "today": date.today(), **_perms(request.user)}
    ctx.update(_counts(obj, contracts))
    ctx["tab_label"] = next(t["label"] for t in tabs if t["key"] == tab)
    ctx["more_hot"] = any(ctx["counts"].get(t["key"]) and t["key"] in ctx["hot"] for t in tabs if not t["main"])
    ctx["more_active"] = any(t["key"] == tab for t in tabs if not t["main"])
    ctx.update(globals()[f"_tab_{tab}"](request, obj, contracts))
    return render(request, f"object/{tab}.html", ctx)


def _approvals(obj):
    """Что ждёт решения по объекту (ТЗ п. 23): собирается из основных сущностей, ничего не дублирует."""
    items = []
    for p in PurchaseRequest.objects.filter(construction_object=obj, status="new").select_related("material", "author"):
        items.append({"kind": "Закупка", "title": f"Заявка {p.number}: {p.material} — {p.quantity.normalize():f} "
                                                   f"{p.material.unit}", "who": p.author, "since": p.created_at.date(),
                      "amount": p.amount, "url": reverse("purchase_detail", args=[p.pk]), "act": "Рассмотреть"})
    for log in WorkLog.objects.filter(assignment__contract__construction_object=obj,
                                      status=WorkLog.Status.SUBMITTED).select_related("assignment__contract",
                                                                                      "assignment__crew",
                                                                                      "assignment__employee",
                                                                                      "created_by"):
        c = log.assignment.contract
        items.append({"kind": "Объём ПТО", "title": f"{c.work_type}: {log.volume.normalize():f} {c.unit} · "
                                                     f"{log.assignment.performer}",
                      "who": log.created_by, "since": log.date, "amount": log.volume * c.price,
                      "url": reverse("worklog_review", args=[log.pk]), "act": "Проверить"})
    for rep in obj.daily_reports.filter(confirmed=False).select_related("author"):
        items.append({"kind": "Отчёт", "title": f"Ежедневный отчёт за {rep.date:%d.%m.%Y}", "who": rep.author,
                      "since": rep.date, "amount": None, "url": reverse("report_detail", args=[rep.pk]),
                      "act": "Подтвердить"})
    for r in obj.remarks.filter(status=Remark.Status.REVIEW).select_related("responsible"):
        items.append({"kind": "Дефект", "title": f"{r.number}: устранение на проверке", "who": r.responsible,
                      "since": r.created_at.date(), "amount": None, "url": reverse("remark_detail", args=[r.pk]),
                      "act": "Принять работу"})
    for t in obj.transport.filter(status=TransportRequest.Status.NEW).select_related("responsible"):
        items.append({"kind": "Транспорт", "title": f"{t.number}: {t.get_kind_display()} на {t.date:%d.%m}",
                      "who": t.responsible, "since": t.created_at.date(), "amount": t.cost or None,
                      "url": tab_url(obj, "transport"), "act": "Открыть"})
    today = date.today()
    for i in items:
        i["age"] = (today - i["since"]).days if i["since"] else 0
    items.sort(key=lambda i: -i["age"])
    return items


def _counts(obj, contracts):
    """Счётчики на вкладках. В hot — то, что ждёт действия (красный)."""
    today = date.today()
    pending = WorkLog.objects.filter(assignment__contract__construction_object=obj,
                                     status=WorkLog.Status.SUBMITTED).count()
    arriving = StockMovement.objects.filter(kind="transfer", received=False, to_warehouse__construction_object=obj).count()
    open_req = PurchaseRequest.objects.filter(construction_object=obj, status__in=PurchaseRequest.OPEN).count()
    late_tasks = obj.tasks.exclude(status="done").filter(due_date__lt=today).count()
    approvals = len(_approvals(obj))
    have = set(obj.safety_docs.values_list("kind", flat=True))
    safety_bad = sum(r.is_open for r in obj.safety.all()) + sum(1 for k in ObjectSafetyDoc.REQUIRED if k not in have)
    counts = {
        "work": len(contracts), "purchases": open_req, "materials": arriving,
        "tasks": obj.tasks.exclude(status="done").count(),
        "people": Assignment.objects.filter(contract__construction_object=obj).count(),
        "transport": obj.transport.filter(status__in=TransportRequest.OPEN).count(),
        "remarks": obj.remarks.exclude(status="closed").count(),
        "reports": obj.daily_reports.filter(confirmed=False).count(),
        "docs": obj.documents.count(), "approvals": approvals, "safety": safety_bad,
        "photos": obj.media.count(), "staff": obj.site_staff.filter(status="active").count(),
    }
    staff_missing = sum(1 for e in obj.site_staff.filter(status="active").prefetch_related("docs") if e.missing)
    hot = {k for k, v in (("staff", staff_missing), ("work", pending), ("materials", arriving), ("remarks", counts["remarks"]),
                          ("tasks", late_tasks), ("approvals", approvals), ("safety", safety_bad)) if v}
    return {"counts": counts, "hot": hot, "late_tasks": late_tasks, "pending_logs": pending}


def _money(obj, s):
    """Деньги объекта без двойного учёта (ТЗ п. 7.1, 13):
    оплачено — фактическое движение денег; начислено — оплачено + долг рабочим за принятый объём;
    обязательства — согласованные и заказанные, но ещё не полученные закупки."""
    paid = alerts.object_expenses(obj)
    commitments = sum((p.amount for p in PurchaseRequest.objects.filter(
        construction_object=obj, status__in=("approved", "ordered")) if p.amount), ZERO)
    debt = max(s["workers_due"], ZERO)
    fact = paid + debt
    left = obj.budget - fact - commitments if obj.budget else None
    used = int((fact + commitments) * 100 / obj.budget) if obj.budget else None
    return {"paid": paid, "fact": fact, "debt": debt, "commitments": commitments, "left": left, "used": used,
            "over": bool(obj.budget and fact + commitments > obj.budget)}


def _tab_overview(request, obj, contracts):
    s = summary(contracts)
    m = _money(obj, s)
    payments = list(Payment.objects.filter(contract__construction_object=obj).select_related("contract")[:6])
    tx = list(obj.transactions.all()[:6])
    fin = sorted([{"date": p.date, "title": p.get_kind_display(), "note": p.note or p.contract.work_type,
                   "amount": p.amount, "income": p.is_income} for p in payments] +
                 [{"date": t.date, "title": t.category or t.get_kind_display(), "note": t.description,
                   "amount": t.amount, "income": t.kind == "income"} for t in tx],
                 key=lambda x: x["date"], reverse=True)[:5]
    stages = sorted(contracts, key=lambda c: (c.start_date or date.max))
    total_days = (obj.end_date - obj.start_date).days if obj.start_date and obj.end_date else None
    passed = (date.today() - obj.start_date).days if obj.start_date else None
    return {
        "m": m, "alerts": alerts.for_object(obj, contracts),
        "fin": fin, "stages": stages,
        "time_pct": max(0, min(100, int(passed * 100 / total_days))) if total_days and passed is not None else None,
        "purchases": PurchaseRequest.objects.filter(construction_object=obj).select_related("material")[:5],
        "docs_recent": _documents(obj)[:5],
        "tasks_open": obj.tasks.exclude(status="done").select_related("assignee").order_by("due_date")[:5],
        "history": obj.history.select_related("user")[:6],
    }


def _tab_work(request, obj, contracts):
    all_logs = WorkLog.objects.filter(assignment__contract__construction_object=obj).select_related(
        "assignment__crew", "assignment__employee", "assignment__contract")
    pending = list(all_logs.filter(status=WorkLog.Status.SUBMITTED))
    logs = pending + list(all_logs.exclude(status=WorkLog.Status.SUBMITTED)[:12])
    rows = []
    for c in contracts:
        rows.append({"c": c, "performers": [a.performer for a in c.assignments.all()]})
    return {"rows": rows, "logs": logs, "pending": pending, "logs_total": all_logs.count()}


def _tab_budget(request, obj, contracts):
    s = summary(contracts)
    m = _money(obj, s)
    pays = {k: v or ZERO for k, v in Payment.objects.filter(contract__construction_object=obj).exclude(
        kind=Payment.Kind.INCOME).values_list("kind").annotate(x=Sum("amount"))}
    labor = sum((c.labor_accrued for c in contracts), ZERO)
    open_mat = sum((p.amount for p in PurchaseRequest.objects.filter(
        construction_object=obj, status__in=("approved", "ordered")) if p.amount), ZERO)
    rows = [
        {"name": "Работы (оплата бригадам)", "fact": labor, "paid": pays.get("worker", ZERO), "commit": ZERO},
        {"name": "Материалы", "fact": pays.get("material", ZERO), "paid": pays.get("material", ZERO),
         "commit": open_mat},
        {"name": "Прочие расходы по договорам", "fact": pays.get("other", ZERO), "paid": pays.get("other", ZERO),
         "commit": ZERO},
    ]
    for cat, amount in obj.transactions.filter(kind="expense").values_list("category").annotate(x=Sum("amount")):
        rows.append({"name": cat or "Прочие расходы", "fact": amount, "paid": amount, "commit": ZERO})
    rows = [r for r in rows if r["fact"] or r["paid"] or r["commit"]]
    total = {k: sum((r[k] for r in rows), ZERO) for k in ("fact", "paid", "commit")}
    for r in rows:
        r["share"] = int((r["fact"] + r["commit"]) * 100 / obj.budget) if obj.budget else None
    history = [e for e in obj.history.filter(module=ConstructionObject._meta.verbose_name_plural).select_related("user")
               if "Бюджет" in (e.changes or "")][:10]
    estimates = list(obj.estimates.prefetch_related("items"))
    return {"m": m, "rows": rows, "total": total, "estimates": estimates,
            "estimates_total": sum((e.total for e in estimates), ZERO), "budget_history": history}


def _tab_purchases(request, obj, contracts):
    reqs = list(PurchaseRequest.objects.filter(construction_object=obj).select_related("material", "supplier",
                                                                                         "author"))
    by_status = {k: 0 for k, _ in PurchaseRequest.Status.choices}
    for p in reqs:
        by_status[p.status] += 1
    suppliers = {}
    for p in reqs:
        if p.supplier:
            row = suppliers.setdefault(p.supplier.pk, {"s": p.supplier, "n": 0, "amount": ZERO, "last": None})
            row["n"] += 1
            row["amount"] += p.amount or ZERO
            row["last"] = max(filter(None, [row["last"], p.created_at.date()]))
    whs = list(obj.warehouses.all())
    for mv in StockMovement.objects.filter(kind="in", supplier__isnull=False).filter(
            Q(construction_object=obj) | Q(warehouse__in=whs)).select_related("supplier"):
        row = suppliers.setdefault(mv.supplier.pk, {"s": mv.supplier, "n": 0, "amount": ZERO, "last": None})
        row["n"] += 1
        row["amount"] += (mv.price or ZERO) * mv.quantity
        row["last"] = max(filter(None, [row["last"], mv.date]))
    return {
        "requests": reqs, "by_status": by_status, "statuses": PurchaseRequest.Status.choices,
        "suppliers": sorted(suppliers.values(), key=lambda r: -r["amount"]),
        "expected": (expected := [p for p in reqs if p.status == "ordered"]),
        "expected_count": len(expected) + StockMovement.objects.filter(kind="transfer", received=False,
                                                                       to_warehouse__in=whs).count(),
        "transit": list(StockMovement.objects.filter(kind="transfer", received=False, to_warehouse__in=whs)
                        .select_related("material", "warehouse")),
    }


def _tab_materials(request, obj, contracts):
    whs = list(obj.warehouses.all())
    return {
        "warehouses": [{"w": w, "rows": w.balances(), "pending": list(w.pending_transfers())} for w in whs],
        "plan_fact": [(c, c.material_plan_fact()) for c in contracts if c.material_plan_fact()],
        "movements": StockMovement.objects.filter(
            Q(construction_object=obj) | Q(warehouse__in=whs) | Q(to_warehouse__in=whs)).distinct().select_related(
            "material", "supplier", "construction_object", "warehouse", "to_warehouse")[:30],
    }


def _tab_money(request, obj, contracts):
    s = summary(contracts)
    tx = list(obj.transactions.all())
    payments = list(Payment.objects.filter(contract__construction_object=obj).select_related(
        "contract", "assignment__crew", "assignment__employee"))
    ops = sorted([{"date": p.date, "kind": p.get_kind_display(), "who": p.assignment.performer if p.assignment else "",
                   "base": p.contract.work_type, "note": p.note, "amount": p.amount, "income": p.is_income}
                  for p in payments] +
                 [{"date": t.date, "kind": "Прочий " + ("доход" if t.kind == "income" else "расход"), "who": "",
                   "base": t.category, "note": t.description, "amount": t.amount, "income": t.kind == "income"}
                  for t in tx], key=lambda x: x["date"], reverse=True)
    other_in = sum((t.amount for t in tx if t.kind == "income"), ZERO)
    m = _money(obj, s)
    from finance.state import state_json
    return {"ops": ops[:60], "m": m, "income": s["received"] + other_in,
            "result": s["received"] + other_in - m["paid"], "fin_state": state_json()}


def _tab_people(request, obj, contracts):
    assignments = list(Assignment.objects.filter(contract__construction_object=obj).select_related(
        "crew__leader", "employee", "contract").prefetch_related("crew__members"))
    days = []
    reports = {r.date: r.workers_count for r in obj.daily_reports.filter(date__gte=date.today() - timedelta(days=13))}
    logs = {}
    for log in WorkLog.objects.filter(assignment__contract__construction_object=obj,
                                      date__gte=date.today() - timedelta(days=13)):
        logs[log.date] = logs.get(log.date, 0) + log.people
    for i in range(13, -1, -1):
        d = date.today() - timedelta(days=i)
        days.append({"d": d, "n": reports.get(d) or logs.get(d) or 0})
    peak = max([x["n"] for x in days] + [1])
    for x in days:
        x["h"] = int(x["n"] * 100 / peak)
    roles = [("Руководитель объекта", obj.manager), ("Ответственный менеджер", obj.responsible),
             ("Прораб", obj.foreman), ("Инженер ПТО", obj.pto)]
    return {
        "assignments": assignments, "days": days, "roles": roles,
        "earned": sum((a.earned for a in assignments), ZERO),
        "paid": sum((a.paid for a in assignments), ZERO),
        "due": sum((a.due for a in assignments), ZERO),
        "active_contracts": [c for c in contracts if c.status == WorkContract.Status.ACTIVE],
        "people_days": sum(x["n"] for x in days),
    }


def _tab_staff(request, obj, contracts):
    people = list(obj.site_staff.prefetch_related("docs__document"))
    active = [e for e in people if e.status == "active"]
    required = [(k, label) for k, label in EmployeeDocument.Kind.choices if k in EmployeeDocument.REQUIRED]
    rows = []
    for e in people:
        have = {d.kind for d in e.docs.all()}
        rows.append({"e": e, "req": [(label, k in have) for k, label in required],
                     "done": sum(k in have for k, _ in required), "docs": len(e.docs.all()),
                     "expired": any(d.expired for d in e.docs.all())})
    return {"rows": rows, "required": required, "active_n": len(active),
            "complete_n": sum(1 for e in active if not e.missing),
            "missing_n": sum(1 for e in active if e.missing),
            "expired_n": sum(1 for r in rows if r["expired"] and r["e"].status == "active"),
            "docs_n": sum(r["docs"] for r in rows)}


def _tab_transport(request, obj, contracts):
    items = list(obj.transport.select_related("responsible"))
    open_ = [t for t in items if t.is_open]
    upcoming = sorted((t for t in open_ if t.date >= date.today()), key=lambda t: (t.date, t.time or ""))
    return {"items": items, "open": open_, "next_t": upcoming[0] if upcoming else None,
            "cost": sum((t.cost for t in items if t.status != "cancelled"), ZERO),
            "hours": sum((t.hours or 0 for t in items), 0)}


def _documents(obj):
    """Единый реестр документов объекта (ТЗ п. 17): загруженные файлы + документы, созданные в операциях."""
    docs = []
    for d in obj.documents.all():
        docs.append({"cat": "files", "type": "Файл", "title": d.title, "number": "", "date": d.uploaded_at.date(),
                     "url": d.file.url if d.file else "", "status": "Загружен", "download": True})
    for e in obj.estimates.all():
        docs.append({"cat": "estimates", "type": "Смета", "title": e.title, "number": "", "date": e.created_at.date(),
                     "url": "", "status": f"{e.total:,.0f} ₸".replace(",", " ")})
    for p in PurchaseRequest.objects.filter(construction_object=obj).select_related("material"):
        docs.append({"cat": "purchases", "type": "Заявка на закупку", "title": f"{p.material}", "number": p.number,
                     "date": p.created_at.date(), "url": reverse("purchase_detail", args=[p.pk]),
                     "status": p.get_status_display()})
    for r in obj.daily_reports.all():
        docs.append({"cat": "reports", "type": "Ежедневный отчёт", "title": f"Отчёт за {r.date:%d.%m.%Y}",
                     "number": "", "date": r.date, "url": reverse("report_detail", args=[r.pk]),
                     "status": "Подтверждён" if r.confirmed else "На проверке"})
    for r in obj.remarks.all():
        docs.append({"cat": "quality", "type": "Замечание", "title": r.description[:70], "number": r.number,
                     "date": r.created_at.date(), "url": reverse("remark_detail", args=[r.pk]),
                     "status": r.get_status_display()})
    for t in obj.transport.all():
        docs.append({"cat": "transport", "type": "Заявка на транспорт", "title": t.task, "number": t.number,
                     "date": t.date, "url": "", "status": t.get_status_display()})
    for d in EmployeeDocument.objects.filter(employee__construction_object=obj, document__isnull=True).select_related(
            "employee"):
        docs.append({"cat": "staff", "type": d.get_kind_display(), "title": f"{d}: {d.employee}", "number": "",
                     "date": d.doc_date, "url": reverse("object_staff_card", args=[obj.pk, d.employee_id]),
                     "status": "Загружен", "file": d.main_file.url if d.main_file else ""})
    for d in obj.safety_docs.filter(document__isnull=True):
        docs.append({"cat": "safety", "type": "ОТ и ТБ", "title": str(d), "number": "", "date": d.doc_date,
                     "url": tab_url(obj, "safety"), "status": "Загружен",
                     "file": d.main_file.url if d.main_file else ""})
    for d in obj.docflow.all():
        docs.append({"cat": "docflow", "type": d.get_kind_display(), "title": d.title, "number": d.number,
                     "date": d.doc_date, "url": reverse("docflow_detail", args=[d.pk]),
                     "status": d.get_status_display(), "file": d.file.url if d.file else ""})
    docs.sort(key=lambda d: d["date"], reverse=True)
    return docs


DOC_CATS = [("docflow", "Документооборот"), ("staff", "Сотрудники"), ("safety", "ОТ и ТБ"), ("files", "Файлы"), ("purchases", "Закупки"), ("estimates", "Сметы"), ("reports", "Отчёты"),
            ("quality", "Качество"), ("transport", "Транспорт")]


def _tab_docs(request, obj, contracts):
    docs = _documents(obj)
    return {"documents": docs, "cats": [(k, v, sum(d["cat"] == k for d in docs)) for k, v in DOC_CATS]}


def _tab_tasks(request, obj, contracts):
    tasks = list(obj.tasks.select_related("assignee").order_by("status", "due_date"))
    open_ = [t for t in tasks if t.status != "done"]
    return {"tasks_open": sorted(open_, key=lambda t: (not t.is_overdue, t.due_date or date.max)),
            "tasks_done": [t for t in tasks if t.status == "done"][:15],
            "late": sum(t.is_overdue for t in open_),
            "by_status": [(k, v, sum(t.status == k for t in open_)) for k, v in Task.Status.choices if k != "done"]}


def _tab_reports(request, obj, contracts):
    return {"reports": obj.daily_reports.select_related("author")[:40]}


def _tab_photos(request, obj, contracts):
    items = []
    for m in obj.media.select_related("author"):
        items.append({"url": m.file.url, "video": m.is_video, "cat": m.category, "cat_label": m.get_category_display(),
                      "title": str(m), "date": m.date, "who": m.author, "src": m.stage})
    for r in obj.remarks.exclude(photo=""):
        items.append({"url": r.photo.url, "cat": "defect", "cat_label": "Дефект", "title": r.description[:60],
                      "date": r.created_at.date(), "who": r.author, "src": r.number})
    for rep in obj.daily_reports.exclude(photo=""):
        items.append({"url": rep.photo.url, "cat": "progress", "cat_label": "Ход работ",
                      "title": f"Отчёт за {rep.date:%d.%m}", "date": rep.date, "who": rep.author, "src": "отчёт"})
    for log in WorkLog.objects.filter(assignment__contract__construction_object=obj).exclude(photo="").select_related(
            "assignment__contract"):
        items.append({"url": log.photo.url, "cat": "progress", "cat_label": "Ход работ",
                      "title": log.assignment.contract.work_type, "date": log.date, "who": log.created_by,
                      "src": "выработка"})
    items.sort(key=lambda x: x["date"], reverse=True)
    from objects.models import ObjectMedia
    return {"items": items, "cats": [(k, v, sum(i["cat"] == k for i in items))
                                     for k, v in ObjectMedia.Category.choices]}


def _tab_remarks(request, obj, contracts):
    remarks = list(obj.remarks.select_related("responsible", "construction_object"))
    open_ = [r for r in remarks if r.status != "closed"]
    return {"open": open_, "closed": [r for r in remarks if r.status == "closed"][:15],
            "late": sum(r.is_overdue for r in open_), "critical": sum(r.priority >= 4 for r in open_),
            "review": sum(r.status == "review" for r in open_)}


def _tab_safety(request, obj, contracts):
    items = list(obj.safety.select_related("instructor"))
    slots = ObjectSafetyDoc.slots(obj)
    req = [x for x in slots if x["required"]]
    return {"slots": slots, "slots_done": sum(1 for x in req if x["docs"]), "slots_req": len(req),
            "slots_missing": [x["label"] for x in req if not x["docs"]],
            "docs_expired": sum(d.expired for x in slots for d in x["docs"]),"briefings": [i for i in items if i.kind == "briefing"],
            "permits": [i for i in items if i.kind == "permit"],
            "incidents": [i for i in items if i.kind == "incident"],
            "expired": sum(i.expired for i in items), "expiring": sum(i.expiring for i in items)}


def _tab_approvals(request, obj, contracts):
    decided = obj.history.filter(action__in=(AuditLog.Action.ACCEPT, AuditLog.Action.REJECT)).select_related("user")[:20]
    return {"approvals": _approvals(obj), "decided": decided}


HISTORY_GROUPS = [
    ("object", "Объект", ("Объекты",)),
    ("work", "Работы", ("Договоры (объёмы работ)", "Выработка по дням", "Исполнители на объёмах",
                         "Нормативы материалов")),
    ("purchase", "Закупки и склад", ("Заявки и закупки", "Движения материалов", "Инвентаризации")),
    ("money", "Финансы", ("Платежи по договорам", "Финансовые операции", "Сметы")),
    ("quality", "Качество и задачи", ("Замечания", "Задачи")),
    ("reports", "Отчёты и документы", ("Ежедневные отчёты", "Документы", "Фото и видео")),
    ("site", "Транспорт и охрана труда", ("Транспорт и техника", "Охрана труда", "Документы по ОТ и ТБ объектов")),
    ("staff", "Сотрудники", ("Сотрудники объекта", "Документы сотрудников")),
]


def _tab_history(request, obj, contracts):
    entries = list(obj.history.select_related("user")[:200])
    group_of = {m: key for key, _, mods in HISTORY_GROUPS for m in mods}
    for e in entries:
        e.group = group_of.get(e.module, "other")
    return {"entries": entries,
            "groups": [(k, label, sum(e.group == k for e in entries)) for k, label, _ in HISTORY_GROUPS
                       if any(e.group == k for e in entries)] +
                      ([("other", "Прочее", sum(e.group == "other" for e in entries))]
                       if any(e.group == "other" for e in entries) else [])}


def _tab_closing(request, obj, contracts):
    from objects.views import closing_checklist
    items = closing_checklist(obj)
    blocking = [i for i in items if i["blocking"] and not i["ok"]]
    return {"items": items, "blocking": blocking, "done_count": sum(i["ok"] for i in items)}


# ---------- формы внутри объекта ----------

class DocumentForm(StyledMixin, djforms.ModelForm):
    class Meta:
        model = ObjectDocument
        fields = ["construction_object", "title", "file"]


def _scope(form, obj):
    """Привязывает форму к объекту: объект подставлен и скрыт, в списках — только своё."""
    f = form.fields
    if "construction_object" in f:
        f["construction_object"].initial = obj
        f["construction_object"].widget = djforms.HiddenInput()
        if not form.is_bound:
            form.initial["construction_object"] = obj.pk
    if "contract" in f:
        f["contract"].queryset = f["contract"].queryset.filter(construction_object=obj)
        if f["contract"].queryset.count() == 1:
            form.initial.setdefault("contract", f["contract"].queryset.first().pk)
    if "assignment" in f:
        qs = f["assignment"].queryset.filter(contract__construction_object=obj)
        f["assignment"].queryset = qs
        if not form.initial.get("assignment") and qs.count() == 1:
            form.initial["assignment"] = qs.first().pk
    if "warehouse" in f and not form.initial.get("warehouse"):
        own = obj.warehouses.first()
        if own:
            form.initial["warehouse"] = own.pk


def _scoped(form_class, obj):
    class Scoped(form_class):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            _scope(self, obj)
    Scoped.__name__ = form_class.__name__
    return Scoped


def _remark_done(request, obj):
    from quality.views import _remark_saved
    done = _remark_saved(request)

    def finish(remark):
        done(remark)
        return tab_url(obj, "remarks")
    return finish


def _report_done(request, obj):
    def finish(rep):
        if rep.author_id is None:
            rep.author = request.user
            rep.save(update_fields=["author"])
        return reverse("report_detail", args=[rep.pk])
    return finish


def _media_done(request, obj):
    def finish(m):
        if m.author_id is None:
            m.author = request.user
            m.save(update_fields=["author"])
        return tab_url(obj, "photos")
    return finish


# что: (форма, заголовок, подсказка, вкладка, доп. аргументы формы, кнопка)
NEW = {
    "work": (ContractForm, "Новый вид работ",
             "Что взяли у генподрядчика на этом объекте: вид работ, объём и цену за единицу.", "work", {}, "Сохранить"),
    "output": (WorkLogForm, "Записать выработку",
               "Сколько сделали за день. После проверки ПТО объём попадёт в учёт, а деньги рабочим начислятся сами.",
               "work", {"user": True}, "Записать"),
    "payment": (PaymentForm, "Платёж по объекту",
                "Деньги от генподрядчика, выплата рабочим или расход на материалы. Платёж не подтверждает поставку.",
                "money", {}, "Сохранить"),
    "expense": (TransactionForm, "Прочий доход или расход",
                "Например: аренда техники, доставка, питание.", "money", {}, "Сохранить"),
    "purchase": (PurchaseRequestForm, "Заявка на закупку",
                 "Система проверит бюджет, остатки на складах и последнюю цену. Дальше — согласование руководителем.",
                 "purchases", {"user": True}, "Отправить на согласование"),
    "movement": (StockMovementForm, "Материал: поступление или выдача",
                 "Поступление на склад объекта, выдача в работу, возврат, списание. При нехватке остатка выдача "
                 "не проводится.", "materials", {"user": True}, "Провести"),
    "remark": (RemarkForm, "Новый дефект / замечание", "Ответственному сразу создастся задача на устранение.",
               "remarks", {}, "Сохранить"),
    "task": (TaskForm, "Новая задача", "Исполнитель увидит задачу у себя. Срок и приоритет — по желанию.", "tasks", {},
             "Создать задачу"),
    "report": (DailyReportForm, "Ежедневный отчёт",
               "Короткий отчёт прораба. Выработка и расход материалов за день подтянутся сами. После отправки — "
               "статус «На проверке».", "reports", {}, "Отправить"),
    "doc": (DocumentForm, "Загрузить документ", "Договор, акт, смета, чертёж, исполнительная документация.", "docs", {},
            "Загрузить"),
    "photo": (MediaForm, "Добавить фото или видео", "Можно снять прямо с телефона. JPG, PNG, HEIC, MP4 — до 50 МБ.",
              "photos", {}, "Загрузить"),
    "transport": (TransportForm, "Заявка на транспорт / технику", "Что, куда и когда подать. Статус меняется по мере "
                                                                   "выполнения.", "transport", {}, "Отправить заявку"),
    "employee": (SiteEmployeeForm, "Новый сотрудник объекта",
                 "ФИО, должность и дата приёма. Потом в карточке сотрудника — заявление, приказ, трудовой договор, "
                 "мед. справка 075 и другие документы.", "staff", {}, "Добавить сотрудника"),
    "safety": (SafetyForm, "Охрана труда", "Инструктаж, допуск или удостоверение, происшествие.", "safety", {},
               "Сохранить"),
}


@login_required
def object_new(request, pk, what):
    if what not in NEW:
        raise Http404
    obj = get_object_or_404(ConstructionObject, pk=pk)
    form_class, title, subtitle, tab, kw, submit = NEW[what]
    kwargs = {k: request.user for k in kw}
    if what == "remark":
        success = _remark_done(request, obj)
    elif what == "report":
        success = _report_done(request, obj)
    elif what == "photo":
        success = _media_done(request, obj)
    elif what == "employee":
        def success(e):
            return reverse("object_staff_card", args=[obj.pk, e.pk])
    else:
        success = tab_url(obj, tab)
    return form_page(request, _scoped(form_class, obj), title, success, form_kwargs=kwargs,
                     subtitle=subtitle, submit=submit, back=tab_url(obj, tab),
                     extra={"cur_obj": obj, "form_obj": obj})


@login_required
def object_add(request, pk):
    """Экран «+» внутри объекта: все действия по объекту."""
    obj = get_object_or_404(ConstructionObject, pk=pk)
    return render(request, "object/add.html", {"obj": obj, "cur_obj": obj})


CHOOSE_TITLES = {
    "purchase": "Заявка на закупку", "payment": "Финансовая операция", "report": "Ежедневный отчёт",
    "doc": "Документ", "task": "Задача по объекту", "output": "Выработка", "remark": "Замечание",
}


@login_required
def add_choose(request, what=None):
    """Экран «+» вне объекта: сначала выбрать объект (объектные операции без объекта не создаются)."""
    if what is not None and what not in NEW:
        raise Http404
    objects = [o for o in ConstructionObject.objects.all() if o.is_working] or list(ConstructionObject.objects.all())
    return render(request, "object/choose.html", {
        "objects": objects, "what": what, "what_title": CHOOSE_TITLES.get(what, NEW[what][1] if what else "")})


# ---------- сотрудники объекта: карточка, документы, приказ и договор ----------

def _worker(pk, wid):
    obj = get_object_or_404(ConstructionObject, pk=pk)
    return obj, get_object_or_404(SiteEmployee.objects.select_related("construction_object"), pk=wid,
                                  construction_object=obj)


def _staff_ctx(obj, worker=None):
    return {"cur_obj": obj, "form_obj": obj}


@login_required
def staff_card(request, pk, wid):
    """Карточка сотрудника объекта: весь комплект документов в одном месте."""
    obj, worker = _worker(pk, wid)
    slots = worker.slots()
    return render(request, "object/staff_card.html", {
        "obj": obj, "cur_obj": obj, "w": worker, "slots": slots, "missing": worker.missing,
        "back": tab_url(obj, "staff"), "today": date.today(),
        "done_n": sum(1 for s in slots if s["required"] and s["docs"]),
        "req_n": sum(1 for s in slots if s["required"]), **_perms(request.user)})


@login_required
def staff_edit(request, pk, wid):
    obj, worker = _worker(pk, wid)
    card = reverse("object_staff_card", args=[obj.pk, worker.pk])
    return form_page(request, _scoped(SiteEmployeeForm, obj), f"Сотрудник: {worker.full_name}", card,
                     instance=worker, back=card, extra=_staff_ctx(obj, worker))


@login_required
def staff_upload(request, pk, wid, kind="other"):
    """Загрузить документ сотрудника: фото, скан или файл. По желанию — сразу регистрация в Едином журнале."""
    from django.contrib import messages

    from objects import staffdocs
    if kind not in EmployeeDocument.Kind.values:
        raise Http404
    obj, worker = _worker(pk, wid)
    card = reverse("object_staff_card", args=[obj.pk, worker.pk])

    def done(edoc):
        if request.POST.get("register"):
            number = staffdocs.register(edoc, request.user)
            if number:
                messages.success(request, f"Документ зарегистрирован: № {number}")
            else:
                messages.warning(request, "Файл сохранён, но не зарегистрирован: нет журнала регистрации.")
        return card
    label = dict(EmployeeDocument.Kind.choices)[kind]
    return form_page(request, EmployeeDocumentForm, f"{label} — {worker.full_name}", done,
                     form_kwargs={"employee": worker, "kind": kind}, back=card, submit="Загрузить",
                     subtitle="Сфотографируйте документ телефоном или выберите скан / файл. Он сохранится в карточке "
                              "сотрудника на этом объекте." + (" На сайте по ссылке (демо) файл не сохраняется — "
                                                               "загрузка работает в рабочей системе на сервере."
                                                               if getattr(settings, "DEMO_MODE", False) else ""),
                     extra=_staff_ctx(obj, worker))


@login_required
def staff_generate(request, pk, wid, what):
    """Приказ о приёме или трудовой договор — тем же генератором, что и в «Документах»: на фирменном бланке,
    с предпросмотром, PDF и Word. После создания документ зарегистрирован и лежит в карточке сотрудника."""
    from company.models import Company
    from docflow.models import CaseFile, Journal
    from docflow.views import create_document
    from objects import staffdocs
    if what not in EmployeeDocument.GENERATED:
        raise Http404
    obj, worker = _worker(pk, wid)
    company = Company.get()
    card = reverse("object_staff_card", args=[obj.pk, worker.pk])
    if what == "order":
        kind, initial, title = "order", staffdocs.order_initial(worker, company.director), "Приказ о приёме на работу"
        case = CaseFile.by_index("02-02")
    else:
        kind, initial, title = "universal", staffdocs.contract_initial(worker, company, company.director), \
            "Трудовой договор"
        case = CaseFile.by_index("02-01")
    if case:
        initial["case"] = case.pk

    def prepare(doc):
        if what == "contract":  # трудовой договор — номер по журналу договоров
            doc.subtype = "Трудовой договор"
            doc.journal = Journal.objects.filter(kind="contract", is_active=True).first()
            doc.confidential = True
            doc.save(update_fields=["subtype", "journal", "confidential"])

    def after(doc):
        from . import audit
        edoc = EmployeeDocument.objects.create(employee=worker, kind=what, document=doc, doc_date=doc.doc_date,
                                               title=title)
        audit.log(request, edoc, AuditLog.Action.CREATE)
        return card
    return create_document(request, kind, title=f"{title} — {worker.full_name}",
                           subtitle="Текст уже заполнен по данным сотрудника и объекта — проверьте и при необходимости "
                                    "поправьте. Номер присвоится при создании, документ сразу попадёт в Единый журнал "
                                    "и в карточку сотрудника.",
                           back=card, initial=initial, prepare=prepare, after=after, extra=_staff_ctx(obj, worker))


@login_required
def safety_upload(request, pk, kind="other"):
    """Документ ОТ и ТБ объекта: журнал инструктажа, договор страхования, приказ по ТБ — фото, скан или файл."""
    from django.contrib import messages

    from objects import staffdocs
    if kind not in ObjectSafetyDoc.Kind.values:
        raise Http404
    obj = get_object_or_404(ConstructionObject, pk=pk)
    back = tab_url(obj, "safety")

    def done(d):
        if request.POST.get("register"):
            number = staffdocs.register(d, request.user)
            if number:
                messages.success(request, f"Документ зарегистрирован: № {number}")
            else:
                messages.warning(request, "Файл сохранён, но не зарегистрирован: нет журнала регистрации.")
        return back
    label = dict(ObjectSafetyDoc.Kind.choices)[kind]
    return form_page(request, SafetyDocForm, label, done, form_kwargs={"obj": obj, "kind": kind}, back=back,
                     submit="Загрузить", subtitle=f"Объект «{obj.name}». Сфотографируйте документ или выберите скан / "
                     "файл." + (" На сайте по ссылке (демо) файл не сохраняется — загрузка работает в рабочей "
                               "системе на сервере." if getattr(settings, "DEMO_MODE", False) else ""),
                     extra=_staff_ctx(obj))


def _template_number(kind):
    """Предварительный номер документа по журналу (приказы, договоры или внутренние) — номер расходуется
    только при сохранении, поэтому в форме он «предварительный»."""
    from docflow.models import CaseFile, Journal
    from docflow.services import JOURNAL_FOR
    from objects.staffdocs import DOCFLOW_KIND
    df_kind, case_index = DOCFLOW_KIND.get(kind, ("internal", "02-03"))
    journal = Journal.objects.filter(kind=JOURNAL_FOR.get(df_kind, df_kind), is_active=True).first()
    case = CaseFile.by_index(case_index)
    return (journal.example_for(case) if journal else ""), df_kind, case


@login_required
def staff_template(request, pk, wid, kind, tid=None):
    """«Создать документ по шаблону» в карточке сотрудника: человек заполняет только поля, текст собирается сам
    из шаблона (его правит администратор в «Документы → Шаблоны»). Предпросмотр на бланке, правка текста,
    PDF, Word, JPEG и печать; после сохранения документ зарегистрирован и лежит в карточке сотрудника."""
    from django.contrib import messages
    from django.shortcuts import redirect

    from company.models import Company
    from docflow import services
    from docflow.forms import staff_qs
    from docflow.views import blank_data, letter_blank, order_blank
    from objects import stafftemplates as st
    from objects.models import StaffTemplate
    if kind not in EmployeeDocument.Kind.values:
        raise Http404
    obj, worker = _worker(pk, wid)
    card = reverse("object_staff_card", args=[obj.pk, worker.pk])
    company = Company.get()
    label = dict(EmployeeDocument.Kind.choices)[kind]
    templates = list(StaffTemplate.objects.filter(kind=kind, is_active=True))
    tpl = next((t for t in templates if t.pk == tid), None) if tid else (templates[0] if templates else None)
    if tid and not tpl:
        raise Http404
    number, df_kind, case = _template_number(kind)

    if request.method == "POST" and tpl:
        from objects import staffflow
        text = (request.POST.get("text") or "").strip()
        if not text:
            messages.error(request, "Текст документа пустой — сформируйте его из полей.")
            return redirect(request.path)
        try:
            doc_date = date.fromisoformat(request.POST.get("doc_date") or "")
        except ValueError:
            doc_date = date.today()
        executor = staff_qs().filter(pk=request.POST.get("author") or 0).first()
        edoc = staffflow.create(template=tpl, worker=worker, text=text, user=request.user, request=request,
                                executor=executor, doc_date=doc_date,
                                number_preview=(request.POST.get("number_preview") or "").strip())
        from . import audit
        audit.log(request, edoc, AuditLog.Action.CREATE)
        doc = edoc.document
        messages.success(request, f"«{tpl.name}» создан" + (f", рег. № {doc.number}" if doc.number else "") +
                         ". Распечатайте его, получите подпись сотрудника и загрузите подписанный скан.")
        return redirect("object_staff_doc", obj.pk, worker.pk, edoc.pk)

    objects_qs = ConstructionObject.objects.exclude(status="archive").order_by("name")
    people = list(staff_qs())
    fields, text = [], ""
    if tpl:
        fields = st.form_fields(tpl, worker, company, number)
        text = st.fill(tpl.body, st.text_values(fields, {str(o.pk): o.name for o in objects_qs},
                                                {str(e.pk): e.full_name for e in people}))
    data = blank_data(company, "order" if (tpl and tpl.blank == "order") else "universal", request.user)
    blank_urls = {}
    for key, t in (("order", order_blank()), ("letter", letter_blank())):
        blank_urls[key] = t.file.url if t and t.file and t.is_docx else ""
    blank_urls["plain"] = blank_urls["letter"] or blank_urls["order"]
    data.update({
        "kind": "template", "number": number, "docx": blank_urls.get(tpl.blank if tpl else "order", ""),
        "tpl": {
            "kind": kind, "employee": worker.pk, "card": card, "label": label, "emp_name": worker.full_name,
            "obj_name": obj.name, "obj_id": obj.pk, "journal": services.JOURNAL_FOR.get(df_kind, df_kind),
            "who": services.who(request.user),
            "templates": [{"id": t.pk, "name": t.name, "body": t.body, "blank": t.blank,
                           "edit": reverse("docflow_staff_template_edit", args=[t.pk])} for t in templates],
            "current": tpl.pk if tpl else None,
            "defaults": st.defaults(worker, company, number),
            "specs": {k: list(v) for k, v in st.SPECS.items()},
            "groups": [list(g) for g in st.GROUPS],
            "objects": {str(o.pk): [o.name, o.city or ""] for o in objects_qs},
            "persons": {str(e.pk): e.full_name for e in people},
            "fio": list(st.split_fio(worker.full_name)),
            "blank": st.BLANK,
        },
    })
    by_hand = kind in HAND_SIGNED
    return render(request, "object/staff_template.html", {
        "by_hand": by_hand, "create_label": CREATE_LABELS.get(kind, "Сформировать и сохранить в карточку"),
        "obj": obj, "cur_obj": obj, "form_obj": obj, "w": worker, "kind": kind, "label": label, "tpl": tpl,
        "templates": templates, "fields": fields, "groups": st.grouped(fields), "text": text, "back": card,
        "number": number, "blank_data": data, "people": people,
        "me": None if by_hand else services.employee_of(request.user),
        "objects_list": objects_qs, "can_edit_templates": request.user.is_superuser or request.user.is_staff,
        "today": date.today()})


# Документ подписывает сам сотрудник от руки: подпись директора и печать компании на нём не ставятся
HAND_SIGNED = {"application"}
CREATE_LABELS = {"application": "Создать заявление", "order": "Создать приказ", "contract": "Создать договор"}


def _edoc(pk, wid, did):
    obj, worker = _worker(pk, wid)
    edoc = get_object_or_404(EmployeeDocument.objects.select_related("document", "created_by", "signed_by"),
                             pk=did, employee=worker)
    return obj, worker, edoc


@login_required
def staff_doc(request, pk, wid, did):
    """Карточка документа сотрудника: рег. номер и статус, исходный документ (просмотр, PDF, печать),
    загрузка подписанного скана, смена статуса и история операций."""
    from objects import staffflow
    obj, worker, edoc = _edoc(pk, wid, did)
    doc = edoc.document
    return render(request, "object/staff_doc.html", {
        "obj": obj, "cur_obj": obj, "w": worker, "d": edoc, "doc": doc, "events": staffflow.history(edoc),
        "statuses": EmployeeDocument.Status.choices, "card": reverse("object_staff_card", args=[obj.pk, worker.pk]),
        "accept": ",".join("." + x for x in EmployeeDocument.SIGNED_EXT), "flow": bool(edoc.status),
        "signed_by": _user_name(edoc.signed_by), "created_by": _user_name(edoc.created_by),
        "signed_images": edoc.signed_ext in ("jpg", "jpeg", "png"), "me_name": _user_name(request.user)})


@login_required
def staff_doc_local(request, pk, wid):
    """Сайт по ссылке (демо): карточка документа, созданного и сохранённого в этом браузере. Страница одна
    на сотрудника, документ выбирается по #id=…; файл собирается в браузере (static/blank.js)."""
    from company.models import Company
    from docflow.views import blank_data
    obj, worker = _worker(pk, wid)
    data = blank_data(Company.get(), "universal", request.user)
    data["kind"] = "template"
    return render(request, "object/staff_doc.html", {
        "obj": obj, "cur_obj": obj, "w": worker, "d": None, "doc": None, "events": [], "local": True,
        "statuses": EmployeeDocument.Status.choices, "card": reverse("object_staff_card", args=[obj.pk, worker.pk]),
        "accept": ",".join("." + x for x in EmployeeDocument.SIGNED_EXT), "blank_data": data,
        "me_name": _user_name(request.user)})


def _user_name(user):
    if not user:
        return ""
    from docflow import services
    return services.who(user)


@login_required
def staff_doc_track(request, pk, wid, did, action):
    """Просмотр / скачивание / печать документа — запись в историю и переход к самому файлу."""
    from django.shortcuts import redirect

    from objects import staffflow
    if action not in staffflow.TRACK:
        raise Http404
    obj, worker, edoc = _edoc(pk, wid, did)
    if action == "signed":
        f = edoc.signed_file
    elif action in ("word", "jpeg"):
        x = next((x for x in edoc.extra_files if x["label"].lower() == ("word" if action == "word" else "jpeg")), None)
        f = x["file"] if x else None
    else:
        f = edoc.main_file
    if not f:
        raise Http404
    staffflow.track(edoc, action, request.user)
    return redirect(f.url)


@login_required
def staff_doc_signed(request, pk, wid, did):
    """Загрузка скана документа с собственноручной подписью (PDF, JPG, JPEG, PNG)."""
    from django.contrib import messages
    from django.shortcuts import redirect

    from objects import staffflow
    obj, worker, edoc = _edoc(pk, wid, did)
    back = reverse("object_staff_doc", args=[obj.pk, worker.pk, edoc.pk])
    if request.method != "POST":
        return redirect(back)
    f = request.FILES.get("signed")
    if not f:
        messages.error(request, "Выберите файл скана: PDF, JPG, JPEG или PNG.")
        return redirect(back)
    try:
        staffflow.upload_signed(edoc, f, request.user)
    except staffflow.FlowError as e:
        messages.error(request, str(e))
        return redirect(back)
    from . import audit
    audit.log(request, edoc, AuditLog.Action.UPDATE)
    messages.success(request, "Подписанная копия загружена, статус — «Подписан и загружен». Исходный документ "
                              "сохранён без изменений.")
    return redirect(back)


@login_required
def staff_doc_status(request, pk, wid, did):
    """Смена статуса документа пользователем (с причиной для отклонения) — в историю."""
    from django.contrib import messages
    from django.shortcuts import redirect

    from objects import staffflow
    obj, worker, edoc = _edoc(pk, wid, did)
    back = reverse("object_staff_doc", args=[obj.pk, worker.pk, edoc.pk])
    if request.method == "POST":
        try:
            if staffflow.set_status(edoc, request.POST.get("status", ""), request.user,
                                    request.POST.get("reason", "")):
                messages.success(request, f"Статус: «{edoc.get_status_display()}»")
        except staffflow.FlowError as e:
            messages.error(request, str(e))
    return redirect(back)

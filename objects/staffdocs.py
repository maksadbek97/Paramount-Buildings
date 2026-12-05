"""Сотрудники объекта и их документы: формы, регистрация в Едином журнале и тексты для приказа и договора.

Всё по сотруднику лежит в одной карточке внутри объекта. Загруженный скан или фото можно сразу
зарегистрировать — тогда он получает номер по журналу (приказы, договоры или внутренние) и виден
в «Документах → Единый журнал». Приказ о приёме и трудовой договор создаются здесь же на фирменном
бланке теми же генераторами, что и в «Документах», и тоже регистрируются.
"""
from datetime import date

from django import forms
from django.db import transaction

from core.forms import StyledMixin

from .models import EmployeeDocument, ObjectSafetyDoc, SiteEmployee

# вид документа сотрудника -> (тип документа в документообороте, дело номенклатуры)
# 02-01 — трудовые договоры, 02-02 — приказы по личному составу, 02-03 — личные дела работников
DOCFLOW_KIND = {
    "application": ("internal", "02-03"), "order": ("order", "02-02"), "contract": ("contract", "02-01"),
    "med075": ("internal", "02-03"), "id_card": ("internal", "02-03"), "diploma": ("internal", "02-06"),
    "prom_safety": ("internal", "02-06"), "fire_min": ("internal", "02-06"), "electro": ("internal", "02-06"),
    "safety": ("internal", "06-03"), "other": ("internal", "02-03"),
}
# документы ОТ и ТБ объекта: журналы инструктажей — 06-03, приказы о назначении ответственных — 06-01,
# договор страхования — 04-02 (договоры услуг)
SAFETY_KIND = {
    "j_intro": ("internal", "06-03"), "j_work": ("internal", "06-03"), "j_fire": ("internal", "06-05"),
    "insurance": ("contract", "04-02"), "o_chief": ("order", "06-01"), "o_foreman": ("order", "06-01"),
    "o_engineer": ("order", "06-01"), "o_mech": ("order", "06-01"), "other": ("internal", "06-02"),
}
SAFETY_REGISTER_BY_DEFAULT = {"insurance", "o_chief", "o_foreman", "o_engineer", "o_mech"}
REGISTER_BY_DEFAULT = {"application", "order", "contract"}


class SiteEmployeeForm(StyledMixin, forms.ModelForm):
    fieldsets = [("Сотрудник", "Каждый объект ведёт своих сотрудников. Документы добавляются в карточке сотрудника.",
                  ["construction_object", "full_name", "iin", "position", "phone", "address"]),
                 ("Приём на работу", "Эти данные подставятся в приказ о приёме и трудовой договор.",
                  ["hired_at", "salary", "status", "note"])]
    wide = {"full_name", "note"}

    class Meta:
        model = SiteEmployee
        fields = ["construction_object", "full_name", "iin", "position", "phone", "address", "hired_at", "salary", "status",
                  "note"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk and not self.initial.get("hired_at"):
            self.initial["hired_at"] = date.today()


class EmployeeDocumentForm(StyledMixin, forms.ModelForm):
    register = forms.BooleanField(label="Зарегистрировать в Едином журнале (присвоить рег. номер)", required=False)

    class Meta:
        model = EmployeeDocument
        fields = ["kind", "title", "file", "doc_date", "valid_until"]
        widgets = {"file": forms.ClearableFileInput(attrs={"accept": "image/*,application/pdf,.doc,.docx,.xls,.xlsx"})}

    def __init__(self, *args, employee=None, kind=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.employee = employee
        f = self.fields
        f["file"].required = True
        f["file"].help_text = "Фото с телефона, скан, PDF или Word — до 20 МБ."
        if kind:
            self.initial.setdefault("kind", kind)
        k = self.initial.get("kind") or kind
        if not self.is_bound:
            self.initial.setdefault("register", k in REGISTER_BY_DEFAULT)
        f["register"].help_text = ("Документ получит номер по журналу (приказы, договоры или внутренние) и появится "
                                   "в «Документах → Единый журнал». Файл останется здесь, в карточке сотрудника.")

    def clean_file(self):
        f = self.cleaned_data.get("file")
        if f and getattr(f, "size", 0) > 20 * 1024 * 1024:
            raise forms.ValidationError("Файл больше 20 МБ.")
        return f

    def save(self, commit=True):
        doc = super().save(commit=False)
        doc.employee = self.employee
        if commit:
            doc.save()
        return doc


def register(edoc, user=None):
    """Регистрирует документ сотрудника или документ ОТ и ТБ объекта в документообороте: номер по журналу,
    дело номенклатуры, объект. Файл не копируется — документ ссылается на тот же файл.
    Возвращает рег. номер или "" (если нет журнала)."""
    from docflow import services
    from docflow.models import CaseFile, Document, DocumentFile
    if edoc.document_id:
        return edoc.document.number
    label = edoc.get_kind_display()
    if isinstance(edoc, ObjectSafetyDoc):
        obj, person, salary = edoc.construction_object, "", None
        kind, case_index = SAFETY_KIND.get(edoc.kind, ("internal", "06-02"))
        subtype, title, where = f"Охрана труда · {label}", edoc.title or label, "в документах ОТ и ТБ объекта"
    else:
        emp = edoc.employee
        obj, person, salary = emp.construction_object, emp.full_name, emp.salary
        kind, case_index = DOCFLOW_KIND.get(edoc.kind, ("internal", "02-03"))
        subtype, title = f"Кадровый документ · {label}", f"{edoc.title or label}: {emp.full_name}"
        where = "в карточке сотрудника объекта"
    try:
        with transaction.atomic():
            doc = Document.objects.create(
                kind=kind, subtype=subtype, title=title[:255], doc_date=edoc.doc_date or date.today(),
                construction_object=obj, counterparty=person if kind == "contract" else "",
                contract_type="other" if kind == "contract" else "",
                amount=(salary or None) if kind == "contract" and person else None, file=edoc.file.name,
                valid_until=edoc.valid_until if kind == "contract" else None,
                case=CaseFile.by_index(case_index), status="draft", confidential=bool(person),
                author=services.employee_of(user))
            services.log(doc, "create", f"Загружен {where} «{obj}»", user)
            services.register(doc, user)
            doc.status = "registered"
            doc.save(update_fields=["status"])
            DocumentFile.objects.create(document=doc, file=edoc.file.name, name=edoc.file.name.rsplit("/", 1)[-1],
                                        role="scan", author=services.employee_of(user),
                                        comment=f"{label}" + (f" — {person}" if person else ""))
    except services.ActionError:
        return ""
    edoc.document = doc
    edoc.save(update_fields=["document"])
    return doc.number


class SafetyDocForm(StyledMixin, forms.ModelForm):
    register = forms.BooleanField(label="Зарегистрировать в Едином журнале (присвоить рег. номер)", required=False)

    class Meta:
        model = ObjectSafetyDoc
        fields = ["kind", "title", "file", "doc_date", "valid_until"]
        widgets = {"file": forms.ClearableFileInput(attrs={"accept": "image/*,application/pdf,.doc,.docx,.xls,.xlsx"})}

    def __init__(self, *args, obj=None, kind=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.obj = obj
        self.fields["file"].required = True
        self.fields["file"].help_text = "Фото с телефона, скан, PDF или Word — до 20 МБ."
        if kind:
            self.initial.setdefault("kind", kind)
        if not self.is_bound:
            self.initial.setdefault("register", (self.initial.get("kind") or kind) in SAFETY_REGISTER_BY_DEFAULT)
        self.fields["register"].help_text = ("Документ получит номер по журналу и появится в «Документах → Единый "
                                             "журнал». Файл останется в объекте.")

    def clean_file(self):
        f = self.cleaned_data.get("file")
        if f and getattr(f, "size", 0) > 20 * 1024 * 1024:
            raise forms.ValidationError("Файл больше 20 МБ.")
        return f

    def save(self, commit=True):
        doc = super().save(commit=False)
        doc.construction_object = self.obj
        if commit:
            doc.save()
        return doc


def _money(v):
    return f"{v:,.0f}".replace(",", " ") if v else "______"


def _dt(d):
    return f"{d:%d.%m.%Y}" if d else "«___» ________ 20__ г."


def order_initial(emp, director=None):
    """Приказ о приёме на работу: тема и текст для генератора приказов."""
    obj = emp.construction_object
    who = emp.full_name + (f", ИИН {emp.iin}," if emp.iin else "")
    return {
        "subtype": "Кадровый: о приёме на работу",
        "title": f"О приёме на работу {emp.full_name}",
        "doc_date": (emp.hired_at or date.today()).isoformat(),
        "construction_object": obj.pk,
        "summary": "\n".join([
            f"В соответствии с Трудовым кодексом Республики Казахстан, на основании заявления {emp.full_name} "
            f"и трудового договора",
            f"1. Принять {who} на должность «{emp.position or '________'}» на объект «{obj.name}» "
            f"с {_dt(emp.hired_at)} с окладом {_money(emp.salary)} тенге в месяц.",
            "2. Руководителю объекта ознакомить работника с правилами внутреннего трудового распорядка и провести "
            "вводный инструктаж по охране труда.",
            "3. Контроль за исполнением настоящего приказа оставляю за собой.",
        ]),
    }


def contract_initial(emp, company, director=None):
    """Трудовой договор: заголовок и текст для генератора документов на бланке."""
    obj = emp.construction_object
    boss = director.full_name if director else "________"
    place = obj.name + (f" ({obj.city}{', ' + obj.address if obj.address else ''})" if obj.city or obj.address else "")
    return {
        "letterhead": "blank",
        "title": f"Трудовой договор — {emp.full_name}",
        "doc_date": (emp.hired_at or date.today()).isoformat(),
        "construction_object": obj.pk,
        "summary": "\n".join([
            f"{company.name}, именуемое в дальнейшем «Работодатель», в лице директора {boss}, действующего на "
            f"основании Устава, с одной стороны, и {emp.full_name}" + (f", ИИН {emp.iin}" if emp.iin else "") +
            ", именуемый(ая) в дальнейшем «Работник», с другой стороны, заключили настоящий трудовой договор:",
            f"1. Работник принимается на должность «{emp.position or '________'}» для выполнения работ на объекте "
            f"«{place}».",
            f"2. Дата начала работы — {_dt(emp.hired_at)}. Договор заключён на время выполнения работ на объекте.",
            f"3. Работнику устанавливается оклад {_money(emp.salary)} тенге в месяц. Заработная плата выплачивается "
            "не реже одного раза в месяц.",
            "4. Режим работы — пятидневная рабочая неделя, 40 часов в неделю, в соответствии с Трудовым кодексом "
            "Республики Казахстан.",
            "5. Работник обязуется добросовестно выполнять трудовые обязанности, соблюдать правила внутреннего "
            "трудового распорядка, требования охраны труда и техники безопасности.",
            "6. Работодатель обязуется обеспечить безопасные условия труда, средства индивидуальной защиты и "
            "своевременную выплату заработной платы.",
            "7. Вопросы, не урегулированные договором, решаются по Трудовому кодексу Республики Казахстан.",
            f"Работник: ____________ {emp.initials}" + (f"    Тел.: {emp.phone}" if emp.phone else ""),
        ]),
    }

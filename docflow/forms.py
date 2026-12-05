from django import forms

from objects.models import StaffTemplate
from staff.models import Employee

from .models import CaseFile, DocTask, Document, Journal, Seal, SealUsage, Template

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def staff_qs():
    return Employee.objects.filter(is_active=True, in_staff=True).order_by("full_name")


class StaffMixin:
    staff_fields = ("author", "responsible", "signer", "assignee", "controller", "owner", "issued_to")

    def _setup(self):
        for name in self.staff_fields:
            if name in self.fields:
                self.fields[name].queryset = staff_qs()
        for f in self.fields.values():
            if isinstance(f.widget, forms.DateInput):
                f.widget = DATE


class DocumentForm(StaffMixin, forms.ModelForm):
    """Общая форма документа. Набор полей зависит от типа (KIND_SETS)."""

    COMMON = ["title", "subtype", "doc_date", "construction_object", "department", "author", "responsible",
              "due_date", "priority", "confidential", "case", "summary", "keywords", "file"]
    KIND_SETS = {
        "order": [
            ("Приказ", "Административные, организационные и кадровые приказы. Приказ о приёме удобнее создавать в "
             "карточке сотрудника объекта — текст заполнится сам.",
             ["subtype", "title", "doc_date", "construction_object", "summary"]),
            ("Исполнение", "Пункты приказа превращаются в поручения после регистрации.",
             ["author", "responsible", "due_date", "priority", "signer"]),
            ("Регистрация", "", ["case", "keywords", "file", "confidential"]),
        ],
        "incoming": [
            ("Отправитель", "Входящий номер присвоится при регистрации.",
             ["counterparty", "sender_number", "doc_date", "channel"]),
            ("Содержание", "", ["title", "summary", "construction_object", "contract"]),
            ("Резолюция и срок", "Кому поручено и до какого числа ответить или исполнить.",
             ["responsible", "due_date", "priority", "resolution"]),
            ("Файлы и дело", "Скан или PDF письма обязателен для регистрации.", ["file", "case", "confidential"]),
        ],
        "outgoing": [
            ("Адресат", "", ["counterparty", "channel", "doc_date", "parent"]),
            ("Письмо", "Для письма на фирменном бланке удобнее генератор.",
             ["title", "summary", "construction_object", "contract"]),
            ("Подписание", "", ["author", "signer", "due_date", "priority"]),
            ("Файлы и дело", "", ["file", "case", "confidential"]),
        ],
        "internal": [
            ("Документ", "Служебная записка, протокол, распоряжение и т. п.",
             ["subtype", "title", "doc_date", "department", "summary"]),
            ("Исполнение", "", ["author", "responsible", "due_date", "priority", "construction_object"]),
            ("Файлы и дело", "", ["file", "case", "confidential"]),
        ],
        "contract": [
            ("Стороны и предмет", "", ["contract_type", "counterparty", "title", "construction_object",
                                       "doc_date", "summary"]),
            ("Сумма", "", ["amount", "currency", "vat", "paid"]),
            ("Сроки", "Система напомнит об окончании договора и гарантии.",
             ["valid_from", "valid_until", "guarantee_until", "due_date"]),
            ("Ответственные", "", ["author", "responsible", "signer", "case", "file"]),
        ],
        "universal": [
            ("Документ", "Свободный документ: любой заголовок и текст. Слова в двойных звёздочках — жирным.",
             ["letterhead", "title", "counterparty", "doc_date", "summary"]),
            ("Подпись и исполнитель", "Подпись и печать — галочками в предпросмотре, там же их можно передвинуть.",
             ["author", "signer", "construction_object", "department"]),
            ("Регистрация", "Номер присвоится при создании.", ["case", "confidential"]),
        ],
    }
    WIDE = {"title", "summary", "resolution"}
    LETTERHEAD = [("blank", "На фирменном бланке"), ("plain", "Без бланка (чистый лист)")]

    class Meta:
        model = Document
        fields = ["title", "subtype", "doc_date", "counterparty", "construction_object", "contract", "parent",
                  "department", "author", "responsible", "signer", "due_date", "priority", "confidential", "case",
                  "summary", "keywords", "file", "sender_number", "channel", "resolution", "contract_type",
                  "amount", "currency", "vat", "paid", "valid_from", "valid_until", "guarantee_until"]
        widgets = {"summary": forms.Textarea(attrs={"rows": 4}), "resolution": forms.Textarea(attrs={"rows": 2})}
        labels = {"counterparty": "Контрагент"}

    def __init__(self, *args, kind="other", executor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.kind = kind
        if kind == "universal":
            stamp = self.instance.stamp or {}
            self.fields["letterhead"] = forms.ChoiceField(
                label="Оформление", choices=self.LETTERHEAD, widget=forms.RadioSelect,
                initial="plain" if stamp.get("blank") is False else "blank")
        sets = self.KIND_SETS.get(kind) or [("Документ", "", self.COMMON)]
        used = {n for _, _, names in sets for n in names}
        for name in list(self.fields):
            if name not in used:
                del self.fields[name]
        self.fieldsets = sets
        self.wide = self.WIDE
        self._setup()
        if "author" in self.fields:  # исполнитель — кто подготовил документ («Исп.» внизу письма)
            f = self.fields["author"]
            f.label = "Исполнитель"
            f.help_text = "Кто подготовил документ. По умолчанию — вы."
            f.empty_label = "— выберите исполнителя —"
            if not self.instance.pk and executor and not self.initial.get("author"):
                self.initial["author"] = executor.pk
        if "contract" in self.fields:
            self.fields["contract"].queryset = Document.objects.filter(kind="contract").order_by("-doc_date")
        if "parent" in self.fields:
            self.fields["parent"].queryset = Document.objects.filter(kind="incoming").order_by("-doc_date")
            self.fields["parent"].label = "В ответ на входящее"
        if "case" in self.fields:
            f = self.fields["case"]
            f.queryset = CaseFile.objects.exclude(status="archived").order_by("index", "-year")
            f.required = False  # не выбрано — подставляется дело по умолчанию для типа документа (clean_case)
            f.label = "Дело по номенклатуре"
            f.help_text = "Индекс дела войдёт в регистрационный номер: 07-02/ИСХ-2026-0001."
            f.empty_label = "— выберите дело —"
            if not self.instance.pk and not self.initial.get("case"):
                default = CaseFile.default_for(kind)
                if default:
                    self.initial["case"] = default.pk
        labels = {"incoming": {"counterparty": "Отправитель", "title": "Тема", "doc_date": "Дата письма",
                               "responsible": "Исполнитель"},
                  "outgoing": {"counterparty": "Адресат", "title": "Тема"},
                  "order": {"subtype": "Вид приказа", "summary": "Основание и текст", "responsible": "Контролирует"},
                  "contract": {"title": "Предмет договора (кратко)", "summary": "Предмет и условия"},
                  "universal": {"title": "Заголовок", "counterparty": "Кому (необязательно)",
                                "summary": "Текст документа", "signer": "Подписант"}}
        for name, label in labels.get(kind, {}).items():
            if name in self.fields:
                self.fields[name].label = label
        if kind == "incoming":
            self.fields["counterparty"].required = True
        if kind == "universal":
            if not self.instance.pk and not self.initial.get("signer"):  # подписант по умолчанию — директор
                from company.models import Company
                director = Company.objects.filter(director__isnull=False).values_list("director", flat=True).first()
                if director:
                    self.initial["signer"] = director
            self.fields["summary"].required = True
            self.fields["summary"].widget.attrs["rows"] = 10
            self.fields["summary"].help_text = "Каждый абзац с новой строки."
            self.fields["counterparty"].help_text = "Организация и должность — встанет справа вверху, как в письме."
        if kind == "contract":
            self.fields["counterparty"].required = True
            self.fields["amount"].required = True
            self.fields["contract_type"].required = True

    def clean_case(self):
        case = self.cleaned_data.get("case") or CaseFile.default_for(self.kind, self.data.get("contract_type", ""))
        if not case:
            raise forms.ValidationError("Выберите дело по номенклатуре — каждый документ регистрируется в деле.")
        return case

    def save(self, commit=True):
        doc = super().save(commit=False)
        doc.kind = self.kind
        doc.direction = {"incoming": "in", "outgoing": "out"}.get(self.kind, "internal")
        if not doc.pk:
            doc.status = "registering" if self.kind == "incoming" else "draft"
        if self.kind == "universal":
            doc.stamp = {**(doc.stamp or {}), "blank": self.cleaned_data.get("letterhead") != "plain"}
        if commit:
            doc.save()
            self.save_m2m()
        return doc


class TaskForm(StaffMixin, forms.ModelForm):
    fieldsets = [("Поручение", "", ["title", "description", "document", "construction_object"]),
                 ("Кто и когда", "Перенос срока потом — только с причиной.",
                  ["assignee", "co_assignees", "controller", "due", "priority"])]
    wide = {"title", "description"}

    class Meta:
        model = DocTask
        fields = ["title", "description", "document", "construction_object", "assignee", "co_assignees",
                  "controller", "due", "priority"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._setup()
        self.fields["controller"].queryset = staff_qs()


class CaseForm(StaffMixin, forms.ModelForm):
    fieldsets = [("Дело", "Индекс вида 03-04: номер раздела номенклатуры (01–08) и номер дела в разделе.",
                  ["index", "title", "department", "year", "doc_types", "note"]),
                 ("Хранение", "«По Перечню» — срок по статье Перечня; для расчёта «хранить до» укажите его в годах "
                              "(0 — постоянно).",
                  ["retention", "retention_years", "basis", "responsible", "location", "status"])]
    wide = {"title"}

    class Meta:
        model = CaseFile
        fields = ["index", "title", "department", "year", "doc_types", "note", "retention", "retention_years", "basis",
                  "responsible", "location", "status"]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._setup()


class JournalForm(forms.ModelForm):
    fieldsets = [("Журнал", "", ["name", "kind", "is_active"]),
                 ("Нумерация", "Номер собирается так: индекс дела / префикс – год – номер – суффикс.",
                  ["case_index", "prefix", "suffix", "separator", "use_year", "digits", "reset_yearly"])]

    class Meta:
        model = Journal
        fields = ["name", "kind", "is_active", "prefix", "suffix", "separator", "use_year", "digits", "reset_yearly",
                  "case_index"]


class TemplateForm(StaffMixin, forms.ModelForm):
    fieldsets = [("Шаблон", "", ["name", "code", "category", "is_letterhead", "version", "active_from"]),
                 ("Доступ и подпись", "", ["access", "sign_rule", "author", "is_active"]),
                 ("Содержимое", "Старые документы сохраняют версию шаблона, по которой созданы.", ["body", "file", "preview"])]
    wide = {"body"}

    class Meta:
        model = Template
        fields = ["name", "code", "category", "is_letterhead", "version", "active_from", "access", "sign_rule",
                  "author", "is_active", "body", "file", "preview"]
        widgets = {"body": forms.Textarea(attrs={"rows": 6})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._setup()


class SealForm(StaffMixin, forms.ModelForm):
    fieldsets = [("Печать или подпись", "Для подписи укажите владельца — его образец встанет под документами, "
                  "которые он подписывает.", ["name", "kind", "owner", "location", "access", "is_active"]),
                 ("Образец для документов", "PNG с прозрачным фоном. Загрузить, заменить или обновить образец можно "
                  "в любое время — новые документы сразу пойдут с ним, уже созданные не меняются.", ["image"])]
    wide = {"access", "image"}

    class Meta:
        model = Seal
        fields = ["name", "kind", "owner", "location", "access", "is_active", "image"]
        widgets = {"image": forms.ClearableFileInput(attrs={"accept": "image/png,.png"})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._setup()

    def save(self, commit=True):
        from django.utils import timezone
        obj = super().save(commit=False)
        new_image = "image" in self.changed_data and bool(obj.image)
        if new_image:
            obj.image_version += 1
            obj.image_updated_at = timezone.now()
        if commit:
            obj.save()
            if new_image:
                SealUsage.objects.create(seal=obj, action="update", purpose=f"Образец, версия {obj.image_version}")
        return obj


class StaffTemplateForm(forms.ModelForm):
    """Шаблон кадрового документа: текст с полями {{так}} — его правит администратор без изменения программы."""
    fieldsets = [("Шаблон", "Для какого документа в карточке сотрудника и на каком листе печатать.",
                  ["name", "kind", "blank", "is_active"]),
                 ("Текст шаблона", "Поля в двойных фигурных скобках заполняются в форме, остальной текст "
                                   "печатается как есть.", ["body"])]
    wide = {"body", "name"}

    class Meta:
        model = StaffTemplate
        fields = ["name", "kind", "blank", "is_active", "body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 24, "spellcheck": "false", "class": "st-tpl-body"})}

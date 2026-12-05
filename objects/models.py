from datetime import date

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models

KZ_CITIES = [
    "Астана", "Алматы", "Шымкент", "Караганда", "Актобе", "Атырау", "Актау", "Павлодар",
    "Усть-Каменогорск", "Семей", "Костанай", "Кызылорда", "Уральск", "Петропавловск", "Тараз",
    "Туркестан", "Талдыкорган", "Кокшетау", "Жезказган", "Экибастуз", "Конаев",
]
bin_validator = RegexValidator(r"^\d{12}$", "БИН/ИИН — 12 цифр.")


class Client(models.Model):
    name = models.CharField("Заказчик", max_length=200)
    bin = models.CharField("БИН/ИИН", max_length=12, blank=True, validators=[bin_validator])
    phone = models.CharField("Телефон", max_length=30, blank=True)
    email = models.EmailField("Email", blank=True)
    note = models.TextField("Примечание", blank=True)

    class Meta:
        verbose_name = "Заказчик"
        verbose_name_plural = "Заказчики"
        ordering = ["name"]

    def __str__(self):
        return self.name


class ConstructionObject(models.Model):
    class Status(models.TextChoices):
        PLANNED = "planned", "Черновик"
        PREPARING = "preparing", "Подготовка"
        IN_PROGRESS = "in_progress", "Активный"
        PAUSED = "paused", "Приостановлен"
        FINISHING = "finishing", "Завершение"
        ACCEPTANCE = "acceptance", "Приёмка"
        DONE = "done", "Закрыт"
        ARCHIVE = "archive", "Архив"

    class Kind(models.TextChoices):
        RESIDENTIAL = "residential", "Жилой дом"
        COMMERCIAL = "commercial", "Коммерческий объект"
        SOCIAL = "social", "Социальный объект"
        INDUSTRIAL = "industrial", "Промышленный / склад"
        INFRA = "infra", "Инфраструктура"
        OTHER = "other", "Другое"

    code = models.CharField("Код объекта", max_length=30, blank=True)
    name = models.CharField("Название объекта", max_length=200)
    kind = models.CharField("Тип объекта", max_length=20, choices=Kind.choices, blank=True)
    coordinates = models.CharField("Координаты", max_length=60, blank=True,
                                   help_text="Широта, долгота — например: 51.1282, 71.4304")
    city = models.CharField("Город", max_length=40, blank=True, choices=[(c, c) for c in KZ_CITIES])
    address = models.CharField("Адрес", max_length=300, blank=True)
    client = models.ForeignKey(
        Client, verbose_name="Заказчик", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="construction_objects",
    )
    general_contractor = models.ForeignKey(
        Client, verbose_name="Генподрядчик", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="gc_objects",
    )
    contract_number = models.CharField("Договор №", max_length=60, blank=True)
    contract_amount = models.DecimalField("Сумма договора, ₸", max_digits=16, decimal_places=2, default=0)
    budget = models.DecimalField("Бюджет (план расходов), ₸", max_digits=16, decimal_places=2, default=0)
    manager = models.ForeignKey(
        "staff.Employee", verbose_name="Руководитель проекта", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="managed_objects",
    )
    foreman = models.ForeignKey(
        "staff.Employee", verbose_name="Прораб", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="foreman_objects",
    )
    pto = models.ForeignKey(
        "staff.Employee", verbose_name="Инженер ПТО", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="pto_objects",
    )
    responsible = models.ForeignKey(
        "staff.Employee", verbose_name="Ответственный менеджер", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="responsible_objects",
    )
    status = models.CharField("Статус", max_length=20, choices=Status.choices, default=Status.PREPARING)
    status_before_pause = models.CharField("Статус до приостановки", max_length=20, blank=True, editable=False)
    start_date = models.DateField("Дата начала", null=True, blank=True)
    end_date = models.DateField("Плановое завершение", null=True, blank=True)
    description = models.TextField("Описание", blank=True)
    photo = models.ImageField("Фото объекта", upload_to="objects/", blank=True,
                              help_text="Фото или визуализация. Если не загрузить — будет картинка по умолчанию.")
    created_at = models.DateTimeField("Создан", auto_now_add=True)

    class Meta:
        verbose_name = "Объект"
        verbose_name_plural = "Объекты"
        ordering = ["-created_at"]
        permissions = [("close_object", "Может закрывать и архивировать объекты")]

    def __str__(self):
        return f"{self.code} · {self.name}" if self.code else self.name

    @property
    def is_paused(self):
        return self.status == self.Status.PAUSED

    @property
    def days_left(self):
        """Сколько дней до плановой даты завершения (отрицательное — просрочено)."""
        from datetime import date
        if not self.end_date or self.is_closed:
            return None
        return (self.end_date - date.today()).days

    @property
    def cover(self):
        """Картинка для плитки: своё фото или красивая заглушка."""
        from django.templatetags.static import static
        if self.photo:
            return self.photo.url
        name = self.name.lower()
        if "склад" in name or "завод" in name or "цех" in name:
            n = 4
        elif "школ" in name or "сад" in name or "больниц" in name:
            n = 3
        elif "центр" in name or "офис" in name or "бц" in name:
            n = 2
        else:
            n = 1
        return static(f"img/objects/{n}.svg")

    @property
    def is_closed(self):
        return self.status in (self.Status.DONE, self.Status.ARCHIVE)

    @property
    def is_working(self):
        return self.status in (self.Status.PREPARING, self.Status.IN_PROGRESS, self.Status.FINISHING,
                               self.Status.ACCEPTANCE)


class ObjectDocument(models.Model):
    construction_object = models.ForeignKey(
        ConstructionObject, verbose_name="Объект", on_delete=models.CASCADE,
        related_name="documents",
    )
    title = models.CharField("Название", max_length=200)
    file = models.FileField("Файл", upload_to="documents/%Y/%m/")
    uploaded_at = models.DateTimeField("Загружен", auto_now_add=True)

    class Meta:
        verbose_name = "Документ"
        verbose_name_plural = "Документы"
        ordering = ["-uploaded_at"]

    def __str__(self):
        return self.title


def _next(model, prefix):
    from warehouse.models import next_number
    return next_number(model, prefix)


class TransportRequest(models.Model):
    """Заявка на транспорт или технику для объекта."""

    class Kind(models.TextChoices):
        DUMP = "dump", "Самосвал"
        CRANE = "crane", "Автокран"
        EXCAVATOR = "excavator", "Экскаватор"
        PUMP = "pump", "Бетононасос"
        MANIPULATOR = "manipulator", "Манипулятор"
        LOADER = "loader", "Погрузчик"
        CAR = "car", "Легковой / доставка людей"
        OTHER = "other", "Другое"

    class Status(models.TextChoices):
        NEW = "new", "Новая"
        APPROVED = "approved", "Согласована"
        ASSIGNED = "assigned", "Назначена"
        IN_WORK = "in_work", "В работе"
        DONE = "done", "Завершена"
        CANCELLED = "cancelled", "Отменена"

    OPEN = ("new", "approved", "assigned", "in_work")

    number = models.CharField("Номер", max_length=20, unique=True, editable=False)
    construction_object = models.ForeignKey(ConstructionObject, verbose_name="Объект", on_delete=models.CASCADE,
                                            related_name="transport")
    kind = models.CharField("Тип транспорта / техники", max_length=12, choices=Kind.choices)
    task = models.CharField("Задача", max_length=200, help_text="Например: вывоз грунта, подача газоблока на 5 этаж")
    route = models.CharField("Маршрут", max_length=200, blank=True)
    date = models.DateField("Дата подачи")
    time = models.TimeField("Время подачи", null=True, blank=True)
    responsible = models.ForeignKey("staff.Employee", verbose_name="Ответственный", null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="+")
    driver = models.CharField("Водитель / машинист", max_length=120, blank=True)
    status = models.CharField("Статус", max_length=10, choices=Status.choices, default=Status.NEW)
    mileage = models.DecimalField("Пробег, км", max_digits=10, decimal_places=1, null=True, blank=True)
    hours = models.DecimalField("Моточасы", max_digits=8, decimal_places=1, null=True, blank=True)
    cost = models.DecimalField("Стоимость (аренда, топливо), ₸", max_digits=14, decimal_places=2, default=0)
    note = models.CharField("Примечание", max_length=300, blank=True)
    created_at = models.DateTimeField("Создана", auto_now_add=True)

    class Meta:
        verbose_name = "Заявка на транспорт"
        verbose_name_plural = "Транспорт и техника"
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.number}: {self.get_kind_display()} — {self.task}"

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = _next(TransportRequest, "ТР")
        super().save(*args, **kwargs)

    @property
    def is_open(self):
        return self.status in self.OPEN


class SafetyRecord(models.Model):
    """Охрана труда: инструктажи, допуски и удостоверения, происшествия."""

    class Kind(models.TextChoices):
        BRIEFING = "briefing", "Инструктаж"
        PERMIT = "permit", "Допуск / удостоверение"
        INCIDENT = "incident", "Происшествие"

    construction_object = models.ForeignKey(ConstructionObject, verbose_name="Объект", on_delete=models.CASCADE,
                                            related_name="safety")
    kind = models.CharField("Что", max_length=10, choices=Kind.choices, default=Kind.BRIEFING)
    title = models.CharField("Название", max_length=200,
                             help_text="Например: повторный инструктаж, допуск к работам на высоте, падение инструмента")
    date = models.DateField("Дата")
    participants = models.TextField("Участники", blank=True, help_text="Кто прошёл инструктаж или кого касается")
    instructor = models.ForeignKey("staff.Employee", verbose_name="Инструктирующий / ответственный", null=True,
                                   blank=True, on_delete=models.SET_NULL, related_name="+")
    valid_until = models.DateField("Действует до", null=True, blank=True, help_text="Для допусков и удостоверений")
    measures = models.TextField("Меры устранения", blank=True, help_text="Для происшествий")
    confirmed = models.BooleanField("Прохождение подтверждено / закрыто", default=False)
    created_at = models.DateTimeField("Создано", auto_now_add=True)

    class Meta:
        verbose_name = "Запись по охране труда"
        verbose_name_plural = "Охрана труда"
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.title}"

    @property
    def expired(self):
        return bool(self.valid_until and self.valid_until < date.today())

    @property
    def expiring(self):
        from datetime import date
        return bool(self.valid_until and not self.expired and (self.valid_until - date.today()).days <= 14)

    @property
    def is_open(self):
        """Требует действия: незакрытое происшествие, неподтверждённый инструктаж, просроченный допуск."""
        return (not self.confirmed and self.kind != self.Kind.PERMIT) or self.expired


class ObjectMedia(models.Model):
    """Фото и видео с объекта."""

    class Category(models.TextChoices):
        PROGRESS = "progress", "Ход работ"
        BEFORE_AFTER = "before_after", "До / после"
        DEFECT = "defect", "Дефект"
        DELIVERY = "delivery", "Поставка"
        SAFETY = "safety", "Безопасность"
        OTHER = "other", "Прочее"

    construction_object = models.ForeignKey(ConstructionObject, verbose_name="Объект", on_delete=models.CASCADE,
                                            related_name="media")
    file = models.FileField("Фото или видео", upload_to="media/%Y/%m/",
                            help_text="JPG, PNG, HEIC или MP4, до 50 МБ")
    category = models.CharField("Категория", max_length=12, choices=Category.choices, default=Category.PROGRESS)
    caption = models.CharField("Описание", max_length=300, blank=True)
    stage = models.CharField("Этап / место", max_length=120, blank=True, help_text="Например: секция 2, 5 этаж")
    date = models.DateField("Дата съёмки")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="Автор", null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="+", editable=False)
    created_at = models.DateTimeField("Загружено", auto_now_add=True)

    class Meta:
        verbose_name = "Фото / видео"
        verbose_name_plural = "Фото и видео"
        ordering = ["-date", "-id"]

    def __str__(self):
        return self.caption or f"Фото {self.date:%d.%m.%Y}"

    @property
    def is_video(self):
        return self.file.name.lower().rsplit(".", 1)[-1] in ("mp4", "mov", "webm")


class FileDocMixin:
    """Общее у документов с файлом (сотрудника и ОТ и ТБ объекта): файл, просмотр, рег. номер, срок."""

    @property
    def main_file(self):
        """Файл для просмотра и скачивания: загруженный или созданный документ (PDF)."""
        if self.file:
            return self.file
        if self.document_id and self.document.file:
            return self.document.file
        return None

    @property
    def ext(self):
        f = self.main_file
        name = f.name if f else ""
        return name.rsplit(".", 1)[-1].lower() if "." in name else ""

    @property
    def is_image(self):
        return self.ext in ("jpg", "jpeg", "png", "gif", "webp", "heic", "bmp")

    @property
    def reg_number(self):
        return self.document.number if self.document_id else ""

    @property
    def expired(self):
        return bool(self.valid_until and self.valid_until < date.today())

    @property
    def expiring(self):
        """Срок истекает в ближайшие 30 дней — пора продлевать."""
        return bool(self.valid_until and not self.expired and (self.valid_until - date.today()).days <= 30)


class SiteEmployee(models.Model):
    """Сотрудник объекта. У каждого объекта свой список сотрудников и свои кадровые документы:
    один и тот же человек на двух объектах — две отдельные карточки со своими документами."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Работает"
        FIRED = "fired", "Уволен"

    construction_object = models.ForeignKey(ConstructionObject, verbose_name="Объект", on_delete=models.CASCADE,
                                            related_name="site_staff")
    full_name = models.CharField("ФИО", max_length=200)
    iin = models.CharField("ИИН", max_length=12, blank=True,
                           validators=[RegexValidator(r"^\d{12}$", "ИИН — 12 цифр.")])
    position = models.CharField("Должность / профессия", max_length=120, blank=True,
                                help_text="Например: каменщик, электрик, мастер участка")
    phone = models.CharField("Телефон", max_length=30, blank=True)
    address = models.CharField("Адрес проживания", max_length=255, blank=True)
    hired_at = models.DateField("Дата приёма", null=True, blank=True)
    salary = models.DecimalField("Оклад / ставка, ₸", max_digits=12, decimal_places=2, default=0)
    status = models.CharField("Статус", max_length=10, choices=Status.choices, default=Status.ACTIVE)
    note = models.CharField("Примечание", max_length=255, blank=True)
    created_at = models.DateTimeField("Добавлен", auto_now_add=True)

    class Meta:
        verbose_name = "Сотрудник объекта"
        verbose_name_plural = "Сотрудники объекта"
        ordering = ["status", "full_name"]

    def __str__(self):
        return self.full_name

    @property
    def initials(self):
        """Иванов Иван Иванович -> Иванов И. И."""
        p = self.full_name.split()
        return p[0] + (" " + " ".join(x[0] + "." for x in p[1:3]) if len(p) > 1 else "") if p else ""

    def slots(self):
        """Комплект документов: каждый вид — есть ли он, сами документы и можно ли создать его здесь."""
        have = {}
        for d in self.docs.all():
            have.setdefault(d.kind, []).append(d)
        out = []
        with_tpl = set(StaffTemplate.objects.filter(is_active=True).values_list("kind", flat=True))
        for kind, label in EmployeeDocument.Kind.choices:
            docs = have.get(kind, [])
            required = kind in EmployeeDocument.REQUIRED
            if docs or kind in EmployeeDocument.SHOWN or kind == "other":
                out.append({"kind": kind, "label": label, "docs": docs, "required": required,
                            "generate": kind in EmployeeDocument.GENERATED, "templates": kind in with_tpl,
                            "term": kind in EmployeeDocument.WITH_TERM})
        return out

    @property
    def missing(self):
        have = {d.kind for d in self.docs.all()}
        return [label for kind, label in EmployeeDocument.Kind.choices
                if kind in EmployeeDocument.REQUIRED and kind not in have]


class EmployeeDocument(FileDocMixin, models.Model):
    """Документ сотрудника объекта: скан, фото или файл — или документ, созданный здесь же
    (приказ о приёме, трудовой договор). Если документ зарегистрирован, он есть и в Едином журнале."""

    class Kind(models.TextChoices):
        APPLICATION = "application", "Заявление на работу"
        ORDER = "order", "Приказ о приёме"
        CONTRACT = "contract", "Трудовой договор"
        MED075 = "med075", "Мед. справка 075 (с флюорографией)"
        ID_CARD = "id_card", "Удостоверение личности"
        DIPLOMA = "diploma", "Квалификационное удостоверение по профессии"
        PROM = "prom_safety", "Удостоверение по промышленной безопасности"
        FIRE = "fire_min", "Удостоверение по пожарно-техническому минимуму"
        ELECTRO = "electro", "Удостоверение по электробезопасности (до 1000 В)"
        SAFETY = "safety", "Инструктаж и допуск по охране труда"
        OTHER = "other", "Другой документ"

    # Список «Необходимые журналы, документы и приказы по ОТ и ТБ» (пп. 4–7, 9–12) + удостоверение личности
    REQUIRED = ("application", "order", "contract", "med075", "id_card", "diploma", "prom_safety", "fire_min")
    SHOWN = REQUIRED + ("electro",)  # электробезопасность — для тех, кто работает с электроустановками
    WITH_TERM = ("med075", "diploma", "prom_safety", "fire_min", "electro", "safety")  # у документа есть срок
    GENERATED = ("order", "contract")  # можно создать прямо в карточке сотрудника на фирменном бланке

    class Status(models.TextChoices):
        # Документ по шаблону — только бланк, по которому сотрудник пишет и подписывает документ: в журнал он
        # не попадает. Регистрируется загруженный подписанный файл — он и есть основной документ.
        CREATED = "created", "Не зарегистрирован"
        REGISTERED = "registered", "Зарегистрирован"

    SIGNED_EXT = ("pdf", "jpg", "jpeg", "png")  # форматы подписанной сканированной копии

    employee = models.ForeignKey(SiteEmployee, verbose_name="Сотрудник", on_delete=models.CASCADE,
                                 related_name="docs")
    kind = models.CharField("Вид документа", max_length=12, choices=Kind.choices, default=Kind.OTHER)
    title = models.CharField("Название", max_length=200, blank=True,
                             help_text="Необязательно. Например: справка 075/у от поликлиники № 4")
    file = models.FileField("Файл (фото, скан, PDF, Word)", upload_to="staff/%Y/", blank=True)
    doc_date = models.DateField("Дата документа", default=date.today)
    valid_until = models.DateField("Действует до", null=True, blank=True,
                                   help_text="Для мед. справки, удостоверения, допуска — система подсветит срок")
    document = models.ForeignKey("docflow.Document", verbose_name="Документ в журнале", null=True, blank=True,
                                 on_delete=models.SET_NULL, related_name="staff_docs")
    uploaded_at = models.DateTimeField("Загружен", auto_now_add=True)
    # Документ, сформированный по шаблону: «created» — есть только бланк для заполнения (не зарегистрирован),
    # «registered» — загружен подписанный файл, он получил рег. номер в Едином журнале. У сканов — пусто.
    status = models.CharField("Статус", max_length=10, choices=Status.choices, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="Создал", null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="+")
    signed_file = models.FileField("Подписанная копия (скан)", upload_to="staff/signed/%Y/", blank=True)
    signed_at = models.DateTimeField("Подписанная копия загружена", null=True, blank=True)
    signed_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="Загрузил подписанную копию", null=True,
                                  blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        verbose_name = "Документ сотрудника"
        verbose_name_plural = "Документы сотрудников"
        ordering = ["kind", "-doc_date", "-id"]

    def __str__(self):
        return self.title or self.get_kind_display()

    @property
    def tone(self):
        return {"created": "gray", "registered": "ok"}.get(self.status, "gray")

    @property
    def from_template(self):
        """Сформирован по шаблону в карточке сотрудника: бланк для заполнения + загруженный подписанный файл."""
        return bool(self.status)

    @property
    def template_files(self):
        """Бланк, сформированный по шаблону, в трёх форматах: [{file, name, label, ext}] — PDF, Word, JPEG.
        Загруженный подписанный файл сюда не входит."""
        if not self.document_id or self.file:
            return []
        files = [f for f in self.document.files.order_by("-version", "-id") if f.file and f.role != "signed"]
        out = []
        for ext, label in (("pdf", "PDF"), ("docx", "Word"), ("jpg", "JPEG")):
            f = next((x for x in files if x.name.lower().endswith("." + ext) and
                      (ext != "pdf" or x.role == "original")), None)
            if f:
                out.append({"file": f.file, "url": f.file.url, "name": f.name, "label": label, "ext": ext})
            elif ext == "pdf" and self.document.file and not self.signed_file:
                out.append({"file": self.document.file, "url": self.document.file.url, "name": f"{self}.pdf",
                            "label": label, "ext": ext})
        return out

    @property
    def original_file(self):
        """Бланк (PDF), сформированный системой по шаблону. Не меняется после загрузки подписанного файла."""
        return next((x["file"] for x in self.template_files if x["ext"] == "pdf"), None)

    @property
    def signed_ext(self):
        n = self.signed_file.name if self.signed_file else ""
        return n.rsplit(".", 1)[-1].lower() if "." in n else ""

    @property
    def extra_files(self):
        """Word и JPEG того же бланка (созданного по шаблону): [{file, name, label, ext}]."""
        return [x for x in self.template_files if x["ext"] != "pdf"]


class ObjectSafetyDoc(FileDocMixin, models.Model):
    """Документ по охране труда и технике безопасности на уровне объекта: журналы инструктажей,
    договор страхования работников, приказы по ТБ на ответственных. Файл — скан, фото или PDF."""

    class Kind(models.TextChoices):
        J_INTRO = "j_intro", "Журнал вводного инструктажа"
        J_WORK = "j_work", "Журнал инструктажа на рабочем месте"
        J_FIRE = "j_fire", "Журнал инструктажа по пожарной безопасности"
        INSURANCE = "insurance", "Договор страхования работников"
        O_CHIEF = "o_chief", "Приказ по ТБ на начальника участка"
        O_FOREMAN = "o_foreman", "Приказ по ТБ на прорабов"
        O_ENGINEER = "o_engineer", "Приказ по ТБ на инженера ОТ и ТБ"
        O_MECH = "o_mech", "Приказ по ТБ на главного механика"
        OTHER = "other", "Другой документ по ОТ и ТБ"

    REQUIRED = ("j_intro", "j_work", "j_fire", "insurance", "o_chief", "o_foreman", "o_engineer")
    HINTS = {"insurance": "Страхование здоровья работника при исполнении трудовых обязанностей",
             "o_mech": "Если на объекте есть главный механик"}
    WITH_TERM = ("insurance",)

    construction_object = models.ForeignKey(ConstructionObject, verbose_name="Объект", on_delete=models.CASCADE,
                                            related_name="safety_docs")
    kind = models.CharField("Вид документа", max_length=12, choices=Kind.choices, default=Kind.OTHER)
    title = models.CharField("Название", max_length=200, blank=True,
                             help_text="Необязательно. Например: журнал № 2, страховая компания «…»")
    file = models.FileField("Файл (фото, скан, PDF, Word)", upload_to="safety/%Y/", blank=True)
    doc_date = models.DateField("Дата документа", default=date.today)
    valid_until = models.DateField("Действует до", null=True, blank=True,
                                   help_text="Для договора страхования — система подсветит окончание")
    document = models.ForeignKey("docflow.Document", verbose_name="Документ в журнале", null=True, blank=True,
                                 on_delete=models.SET_NULL, related_name="safety_docs")
    uploaded_at = models.DateTimeField("Загружен", auto_now_add=True)

    class Meta:
        verbose_name = "Документ по ОТ и ТБ объекта"
        verbose_name_plural = "Документы по ОТ и ТБ объектов"
        ordering = ["kind", "-doc_date", "-id"]

    def __str__(self):
        return self.title or self.get_kind_display()

    @classmethod
    def slots(cls, obj):
        have = {}
        for d in obj.safety_docs.select_related("document"):
            have.setdefault(d.kind, []).append(d)
        return [{"kind": k, "label": label, "docs": have.get(k, []), "required": k in cls.REQUIRED,
                 "hint": cls.HINTS.get(k, ""), "term": k in cls.WITH_TERM}
                for k, label in cls.Kind.choices]


HIRING_ORDER_TEMPLATE = """ПРИКАЗ
№ {{номер_приказа}}
«{{дата_приказа}}»
<div align="center">
О ПРИЁМЕ НА РАБОТУ
</div>
В соответствии с Трудовым кодексом Республики Казахстан и на основании заявления работника о приёме на работу,
ПРИКАЗЫВАЮ:
1. Принять {{ФИО_сотрудника}} на работу на должность {{должность}} с {{дата_приёма}}.
2. Определить местом выполнения трудовых обязанностей строительный объект {{название_объекта}}, расположенный в городе {{город}}.
3. Установить работнику должностной оклад согласно штатному расписанию.
4. Отделу кадров обеспечить оформление необходимых кадровых документов и внесение соответствующих сведений о приёме на работу.
5. Контроль за исполнением настоящего приказа возложить на ответственного за организацию работ на объекте — {{ответственный}}.
6. Настоящий приказ вступает в силу с даты его подписания.

Основание: заявление {{ФИО_сотрудника}} о приёме на работу от {{дата_заявления}}.

{{должность_руководителя}} ______________ /{{ФИО_директора}}/

С приказом ознакомлен:
{{ФИО_сотрудника}} ______________
«{{дата_ознакомления}}»"""


# Заявление о приёме на работу: печатается на чистом листе, сотрудник подписывает его собственноручно,
# подписанный скан загружается в карточку документа. Подпись и печать компании на заявлении не ставятся.
HIRING_APPLICATION_TEMPLATE = """<div align="right">
{{Кому_должность}}
{{Кому_ФИО}}
от {{От_кого}}
ИИН: {{ИИН_сотрудника}}
Адрес проживания: {{Адрес_сотрудника}}
Телефон: {{Телефон_сотрудника}}
</div>

<div align="center">

ЗАЯВЛЕНИЕ

</div>

Прошу принять меня на работу в {{Название_организации}} на должность {{Должность_сотрудника}} с {{Дата_начала_работы}} для выполнения трудовых обязанностей на строительном объекте {{Название_объекта}}, расположенном в городе {{Город}}.

С условиями труда, должностными обязанностями и правилами внутреннего трудового распорядка обязуюсь ознакомиться.



«{{Дата_заявления}}»

Подпись: _______________

{{ФИО_сотрудника}}"""

class StaffTemplate(models.Model):
    """Шаблон кадрового документа (приказ о приёме, заявление, договор…): текст с полями {{так}}.
    В карточке сотрудника человек заполняет только поля — текст собирается сам. Текст шаблона правит
    администратор в «Документы → Шаблоны», без изменения программы."""

    class Blank(models.TextChoices):
        ORDER = "order", "Фирменный бланк приказа"
        LETTER = "letter", "Фирменный бланк письма"
        PLAIN = "plain", "Чистый лист (без бланка)"

    name = models.CharField("Название шаблона", max_length=150)
    kind = models.CharField("Для какого документа сотрудника", max_length=12, choices=EmployeeDocument.Kind.choices,
                            default=EmployeeDocument.Kind.ORDER,
                            help_text="В карточке сотрудника кнопка «Создать по шаблону» появится у этого документа")
    body = models.TextField(
        "Текст шаблона",
        help_text="Поля пишутся в двойных фигурных скобках: {{ФИО_сотрудника}}, {{должность}}, {{дата_приёма}}, "
                  "{{название_объекта}}, {{город}}, {{ответственный}}, {{номер_приказа}}, {{дата_приказа}}, "
                  "{{дата_заявления}}, {{должность_руководителя}}, {{ФИО_директора}}, {{дата_ознакомления}}, "
                  "{{название_компании}}. Любое другое имя в скобках станет полем, которое заполняют вручную. "
                  "Строка из заглавных букв печатается жирным (по центру, если не кончается двоеточием); "
                  "текст между <div align=\"center\"> и </div> — по центру жирным; между <div align=\"right\"> и </div> — "
                  "жирным блоком справа (шапка «кому / от кого»); **так** — жирным. "
                  "Подпись и печать ставятся у первой строки с подчёркиваниями __________ (не короче 10).")
    blank = models.CharField("Оформление", max_length=10, choices=Blank.choices, default=Blank.ORDER)
    is_active = models.BooleanField("Используется", default=True)
    updated_at = models.DateTimeField("Изменён", auto_now=True)

    class Meta:
        verbose_name = "Шаблон кадрового документа"
        verbose_name_plural = "Шаблоны кадровых документов"
        ordering = ["kind", "name"]

    def __str__(self):
        return self.name

    @property
    def fields(self):
        from .stafftemplates import placeholders
        return placeholders(self.body)

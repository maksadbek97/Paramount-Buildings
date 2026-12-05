import shutil
import tempfile
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from company.models import Company
from staff.models import Employee, Position

from . import nomenclature, services
from .models import ArchiveRecord, CaseFile, DocTask, Document, Journal, Seal, SealUsage, Template

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class DocflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser("boss", password="pass12345", last_name="Балтаев")
        director = Employee.objects.create(full_name="Балтаев Нурбек Шарипжанұлы",
                                           position=Position.objects.create(name="Директор"))
        cls.deputy = Employee.objects.create(full_name="Абдужаббаров Максадбек Хусанович")
        Company.objects.create(name="ТОО «Paramount Buildings»", bin="210540033211", director=director)
        cls.out = Journal.objects.create(name="Исходящие", kind="outgoing", prefix="ИСХ", digits=4)
        cls.inc = Journal.objects.create(name="Входящие", kind="incoming", prefix="ВХ", digits=4)
        Journal.objects.create(name="Приказы", kind="order", suffix="ОД", use_year=False, digits=1)
        cls.case = CaseFile.objects.create(index="01-03", title="Исходящая корреспонденция",
                                           doc_types="Исходящие письма")
        cls.tpl = Template.objects.create(name="Основной бланк", code="BLANK-MAIN", is_letterhead=True)
        cls.seal = Seal.objects.create(name="Основная печать", kind="seal")

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.client.force_login(self.user)

    def test_numbers_are_unique_and_sequential(self):
        year = date.today().year
        nums = [self.out.next_number() for _ in range(3)]
        self.assertEqual(nums, [f"ИСХ-{year}-0001", f"ИСХ-{year}-0002", f"ИСХ-{year}-0003"])
        order = Journal.objects.get(kind="order")
        self.assertEqual(order.next_number(), "1-ОД")

    def test_pages_open(self):
        doc = Document.objects.create(kind="order", title="О тесте", status="draft")
        for name in ["docflow_home", "docflow_all", "docflow_orders", "docflow_letters", "docflow_letters_out",
                     "docflow_letters_internal", "docflow_contracts", "docflow_tasks", "docflow_cases",
                     "docflow_journals", "docflow_templates", "docflow_seals", "docflow_archive", "docflow_letter",
                     "docflow_task_new"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        for kind in ["order", "incoming", "outgoing", "internal", "contract", "universal"]:
            self.assertEqual(self.client.get(reverse("docflow_new", args=[kind])).status_code, 200, kind)
        self.assertEqual(self.client.get(reverse("docflow_detail", args=[doc.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("docflow_journal", args=[self.out.pk])).status_code, 200)

    def test_letter_generator_registers_and_logs_seal(self):
        r = self.client.post(reverse("docflow_letter"), {
            "template": self.tpl.pk, "addressee": "Директору ТОО «Заказчик»", "subject": "О графике",
            "body": "Первый абзац.\nВторой абзац.", "sign_mode": "both", "seal": self.seal.pk})
        doc = Document.objects.get(kind="outgoing")
        self.assertRedirects(r, reverse("docflow_detail", args=[doc.pk]) + "?done=1")
        self.assertTrue(doc.number.startswith("07-02/ИСХ-"), doc.number)  # индекс дела / номер
        self.assertEqual(doc.status, "registered")
        self.assertTrue(doc.file.name.endswith(".pdf"))
        self.assertEqual(doc.journal, self.out)
        self.assertEqual(SealUsage.objects.filter(document=doc).count(), 1)
        self.assertTrue(doc.events.filter(kind="register").exists())

    def test_letter_generator_requires_sign_question(self):
        r = self.client.post(reverse("docflow_letter"), {
            "template": self.tpl.pk, "addressee": "Кому", "subject": "Тема", "body": "Текст"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Document.objects.exists())
        self.assertEqual(self.out.documents.count(), 0)

    def test_approval_flow_and_reason_required(self):
        doc = Document.objects.create(kind="outgoing", title="Письмо", counterparty="ТОО", status="draft")
        doc.approvals.create(step=1, role="approver", employee=self.deputy)
        doc.approvals.create(step=2, role="signer", employee=Employee.objects.get(full_name__startswith="Балтаев"))
        url = reverse("docflow_action", args=[doc.pk])
        self.client.post(url, {"action": "to_approval"})
        doc.refresh_from_db()
        self.assertEqual(doc.status, "approval")
        self.client.post(url, {"action": "reject", "reason": ""})
        doc.refresh_from_db()
        self.assertEqual(doc.status, "approval")  # без причины не отклоняется
        self.client.post(url, {"action": "approve"})
        doc.refresh_from_db()
        self.assertEqual(doc.status, "signing")
        self.client.post(url, {"action": "sign"})
        doc.refresh_from_db()
        self.assertEqual(doc.status, "registered")
        self.assertTrue(doc.number)
        self.assertTrue(doc.is_locked)

    def test_incoming_needs_file_and_archive_needs_case(self):
        doc = Document.objects.create(kind="incoming", title="Письмо", counterparty="ТОО", status="registering")
        with self.assertRaises(services.ActionError):
            services.apply_action(doc, "register", self.user)
        doc.status = "executed"
        doc.save()
        with self.assertRaises(services.ActionError):
            services.archive(doc, self.user)
        doc.case = self.case
        doc.save()
        DocTask.objects.create(title="Ответить", document=doc, assignee=self.deputy, due=date.today())
        with self.assertRaises(services.ActionError):
            services.archive(doc, self.user)
        doc.tasks.update(status="done")
        services.archive(doc, self.user)
        self.assertEqual(ArchiveRecord.objects.get(document=doc).case, self.case)
        doc.refresh_from_db()
        self.assertEqual(doc.status, "archived")

    def test_nomenclature_is_loaded(self):
        cases = CaseFile.objects.filter(year=nomenclature.YEAR).exclude(pk=self.case.pk)
        self.assertEqual(cases.count(), len(nomenclature.CASES))
        self.assertEqual({c.section for c in cases}, set(nomenclature.SECTIONS))
        charter = cases.get(index="01-01")
        self.assertEqual((charter.title, charter.retention, charter.retention_years, charter.note),
                         ("Устав ТОО, изменения и дополнения", "Постоянно", 0, "Оригиналы"))
        self.assertEqual(cases.get(index="03-04").retention, "По Перечню")
        self.assertEqual(cases.get(index="05-02").note, "По объектам")
        self.assertEqual(cases.get(index="07-02").section_name, "Переписка")
        page = self.client.get(reverse("docflow_cases")).content.decode()
        self.assertIn("08 · Архив и делопроизводство", page)
        self.assertIn("Ограниченный доступ", page)

    def test_every_document_is_registered_by_nomenclature(self):
        doc = Document.objects.create(kind="incoming", title="Письмо", counterparty="ТОО", status="registering",
                                      file="docflow/x.pdf")
        services.apply_action(doc, "register", self.user)
        doc.refresh_from_db()
        self.assertEqual(doc.case.index, "07-01")  # дело по умолчанию для входящих
        self.assertEqual(doc.number, f"07-01/ВХ-{date.today().year}-0001")
        self.assertIn("дело 07-01", doc.events.get(kind="register").text)
        # выбранное дело — его индекс в номере
        claim = CaseFile.objects.get(index="04-04", year=nomenclature.YEAR)
        doc2 = Document.objects.create(kind="incoming", title="Претензия", counterparty="ТОО", case=claim,
                                       status="registering", file="docflow/y.pdf")
        services.register(doc2, self.user)
        self.assertEqual(doc2.number, f"04-04/ВХ-{date.today().year}-0002")
        # без дела и без дела по умолчанию — не регистрируется
        other = Document.objects.create(kind="other", title="Прочее")
        with self.assertRaises(services.ActionError):
            services.register(other, self.user)
        # журнал без индекса дела — номер как раньше
        Journal.objects.filter(pk=self.inc.pk).update(case_index=False)
        doc3 = Document.objects.create(kind="incoming", title="Ещё", counterparty="ТОО", journal_id=self.inc.pk)
        services.register(doc3, self.user)
        self.assertEqual(doc3.number, f"ВХ-{date.today().year}-0003")
        self.assertEqual(doc3.case.index, "07-01")

    def test_letter_generator_files_into_chosen_case(self):
        case = CaseFile.objects.get(index="07-03", year=nomenclature.YEAR)
        self.client.post(reverse("docflow_letter"), {
            "template": self.tpl.pk, "addressee": "Руководителю ДГД", "subject": "Пояснения",
            "body": "Текст.", "sign_mode": "none", "case": case.pk})
        doc = Document.objects.get(kind="outgoing")
        self.assertEqual(doc.case, case)
        self.assertTrue(doc.number.startswith("07-03/ИСХ-"), doc.number)
        journal = self.client.get(reverse("docflow_journal", args=[self.out.pk])).content.decode()
        self.assertIn(doc.number, journal)
        self.assertIn("Переписка с государственными органами", journal)  # заголовок дела в подсказке

    def test_letter_case_follows_letter_type_and_addressee_optional(self):
        self.client.post(reverse("docflow_letter"), {
            "template": self.tpl.pk, "subject": "О нарушении сроков", "letter_type": "Претензия",
            "body": "Текст.", "sign_mode": "none"})
        doc = Document.objects.get(kind="outgoing")  # без адресата и без выбора дела
        self.assertEqual(doc.case.index, "04-04")
        self.assertTrue(doc.number.startswith("04-04/ИСХ-"), doc.number)
        self.assertEqual(doc.counterparty, "")
        self.assertNotIn("адресат", doc.missing)
        self.assertEqual(CaseFile.for_letter_type("Гарантийное письмо").index, "07-02")
        self.assertEqual(CaseFile.for_letter_type("Запрос").index, "07-04")
        self.assertEqual(CaseFile.for_letter_type("Письмо в государственный орган").index, "07-03")
        self.assertEqual(CaseFile.for_letter_type("что-то другое").index, "07-02")
        page = self.client.get(reverse("docflow_letter")).content.decode()
        self.assertIn('data-case="04-04"', page)

    def test_document_form_defaults_case(self):
        r = self.client.get(reverse("docflow_new", args=["outgoing"]))
        default = CaseFile.default_for("outgoing")
        self.assertEqual(default.index, "07-02")
        self.assertEqual(r.context["form"].initial["case"], default.pk)
        self.assertEqual(CaseFile.default_for("contract", "supply").index, "04-02")
        self.assertEqual(CaseFile.default_for("order").index, "01-03")

    def test_task_postpone_needs_reason(self):
        t = DocTask.objects.create(title="Сделать", assignee=self.deputy, due=date.today())
        url = reverse("docflow_task_act", args=[t.pk])
        self.client.post(url, {"act": "postpone", "due": str(date.today() + timedelta(3)), "reason": ""})
        t.refresh_from_db()
        self.assertEqual(t.due, date.today())
        self.client.post(url, {"act": "postpone", "due": str(date.today() + timedelta(3)), "reason": "Ждём поставку"})
        t.refresh_from_db()
        self.assertEqual(t.due, date.today() + timedelta(3))
        self.client.post(url, {})
        t.refresh_from_db()
        self.assertEqual(t.status, "accepted")


@override_settings(MEDIA_ROOT=MEDIA)
class BlankTests(TestCase):
    """Фирменные бланки Paramount: письмо и приказ в PDF и DOCX на бланке."""

    @classmethod
    def setUpTestData(cls):
        from pathlib import Path

        from django.core.files.base import ContentFile
        cls.user = get_user_model().objects.create_superuser("boss2", password="pass12345")
        director = Employee.objects.create(full_name="Балтаев Нурбек Шарипжанұлы",
                                           position=Position.objects.create(name="Директор"))
        Company.objects.create(name="ТОО «Paramount Buildings»", short_name="Paramount Buildings",
                               bin="210540017144", director=director, phone="+7 775 339 46 16")
        Journal.objects.create(name="Приказы", kind="order", suffix="ОД", use_year=False, digits=1)
        Journal.objects.create(name="Исходящие", kind="outgoing", prefix="ИСХ", digits=4)
        blanks = Path(__file__).resolve().parent / "blanks"
        cls.letter_blank = (blanks / "paramount-blank-pismo.docx").read_bytes()
        cls.order_tpl = Template.objects.create(name="Бланк приказа", code="BLANK-ORD", category="order",
                                                is_letterhead=True)
        cls.order_tpl.file.save("b.docx", ContentFile((blanks / "paramount-blank-prikaz.docx").read_bytes()))

    def setUp(self):
        self.client.force_login(self.user)

    def test_order_text(self):
        from .views import order_text
        basis, points = order_text("В целях организации работы.\nПРИКАЗЫВАЮ:\n1. Первое.\n2) Второе.")
        self.assertEqual(basis, "В целях организации работы.")
        self.assertEqual(points, ["Первое.", "Второе."])
        self.assertEqual(order_text("Только пункт"), ("", ["Только пункт"]))

    def test_letter_bold_markup_spacing_and_margins(self):
        import io
        import re
        import zipfile
        from .blank_docx import letter_docx
        from .pdf import bold_words, layout
        self.assertEqual(bold_words("до **14 декабря** включительно"),
                         [("до", False), ("14", True), ("декабря", True), ("включительно", False)])
        lines = layout(bold_words("а б в г д"), lambda w, b: 10, 5, 40)
        self.assertEqual([len(r) for _, r, _ in lines], [3, 2])  # по ширине: последняя строка не растягивается
        self.assertEqual([j for _, _, j in lines], [True, False])
        data = letter_docx(self.letter_blank, number="07-02/ИСХ-2026-0001", date_text="29.11.2026", addressee="А",
                           subject="Тема", paragraphs=["Срок **не позднее 14 декабря** 2026 года."])
        z = zipfile.ZipFile(io.BytesIO(data))
        xml = z.read("word/document.xml").decode()
        self.assertNotIn("**", xml)
        self.assertIn('<w:b/><w:bCs/><w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr>'
                      '<w:t xml:space="preserve">не позднее 14 декабря</w:t>', xml)
        texts = re.findall(r"<w:p>(.*?)</w:p>", xml)
        i = next(k for k, t in enumerate(texts) if ">Тема<" in t)
        self.assertNotIn("<w:t", texts[i + 1])  # после темы — пустая строка
        self.assertIn('<w:jc w:val="center"/>', texts[i])  # тема по центру
        header = z.read("word/header2.xml").decode()
        self.assertIn('from="-42.55pt,141.5pt" to="467.75pt,141.5pt"', header)  # линия по полям текста

    def test_letter_docx_keeps_blank_header(self):
        import io
        import zipfile

        from .blank_docx import letter_docx
        data = letter_docx(self.letter_blank, number="ИСХ-2026-0001", date_text="22.11.2026",
                           addressee="Директору ТОО «Тест»", subject="О проверке", paragraphs=["Текст & письмо"],
                           signer_pos="Директор", signer_name="Балтаев Н. Ш.", executor="Абдужаббаров М. Х.")
        z = zipfile.ZipFile(io.BytesIO(data))
        xml = z.read("word/document.xml").decode()
        self.assertIn("ИСХ-2026-0001", xml)
        self.assertIn("«22» ноября 2026 г.", xml)
        self.assertIn("Текст &amp; письмо", xml)
        self.assertIn("Исп: Абдужаббаров М. Х.", xml)
        self.assertNotIn("М.Абдужабббаров", xml)
        self.assertIn("210\xa0540\xa0017\xa0144", z.read("word/header2.xml").decode())

    def test_new_order_is_made_on_blank(self):
        r = self.client.post(reverse("docflow_new", args=["order"]), {
            "subtype": "Организационный", "title": "О дежурстве", "doc_date": "2026-11-22",
            "summary": "В целях порядка.\nПРИКАЗЫВАЮ:\n1. Назначить дежурного.", "priority": "normal"})
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        doc = Document.objects.get(kind="order", title="О дежурстве")
        self.assertEqual(doc.template, self.order_tpl)
        self.assertTrue(doc.file.name.endswith(".pdf"))
        names = sorted(f.file.name.rsplit(".", 1)[1] for f in doc.files.all())
        self.assertEqual(names, ["docx", "pdf"])

    def test_templates_page_has_open_and_download(self):
        html = self.client.get(reverse("docflow_templates")).content.decode()
        self.assertIn("Создать приказ", html)
        self.assertIn("Скачать DOCX", html)

    def test_docx_text_is_arial_12(self):
        import io
        import re
        import zipfile

        from .blank_docx import letter_docx, order_docx
        for data in (letter_docx(self.letter_blank, number="1", date_text="22.11.2026", addressee="А", subject="Т",
                                 paragraphs=["П"], executor="И. И."),
                     order_docx(self.order_tpl.file.open("rb").read(), number="1", date_text="22.11.2026",
                                title="О проверке", basis="Основание", points=["Пункт"])):
            xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
            rest = re.sub(r"<w:txbxContent>(?:(?!</w:txbxContent>).)*Исп:.*?</w:txbxContent>", "", xml, flags=re.S)
            self.assertEqual(set(re.findall(r'<w:sz w:val="(\d+)"', rest)), {"24"})  # кроме «Исп:» — 12 pt
            self.assertEqual(set(re.findall(r'w:ascii="([^"]+)"', xml)), {"Arial"})

    def test_executor_line_is_italic_11_and_no_ecp_note(self):
        import io
        import re
        import zipfile
        from pathlib import Path

        from django.conf import settings

        from . import pdf
        from .blank_docx import letter_docx
        # Word на бланке: надпись «Исп: … Тел: …» — 11 pt курсивом, номер бланка — как был, 12 pt
        data = letter_docx(self.letter_blank, number="1", date_text="22.11.2026", addressee="А", subject="Т",
                           paragraphs=["П"], executor="Иванов И. И.", executor_phone="+77001112233",
                           blank_number="000123")
        xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
        runs = re.findall(r"<w:r\b(?:(?!</w:r>).)*?</w:r>", xml, flags=re.S)
        for label in ("Исп: Иванов И. И.", "Тел: +77001112233"):
            mine = [r for r in runs if label in r]
            self.assertTrue(mine, label)
            for r in mine:
                self.assertIn("<w:i/>", r)
                self.assertEqual(set(re.findall(r'<w:sz w:val="(\d+)"', r)), {"22"})
        for r in (r for r in runs if ">000123<" in r):
            self.assertNotIn("<w:i/>", r)
            self.assertEqual(set(re.findall(r'<w:sz w:val="(\d+)"', r)), {"24"})
        # Word без бланка: «Исп.» отдельной строкой — тоже 11 pt курсивом
        data = letter_docx(self.letter_blank, number="1", date_text="22.11.2026", addressee="А", subject="Т",
                           paragraphs=["П"], executor="Иванов И. И.", letterhead=False)
        xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
        self.assertIn('<w:i/><w:iCs/><w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr>'
                      '<w:t xml:space="preserve">Исп: Иванов И. И.</w:t>', xml)
        # надписи «Изображение подписи и печати не является ЭЦП» больше нет ни в PDF, ни в предпросмотре
        src = Path(pdf.__file__).read_text(encoding="utf-8")
        self.assertNotIn("не является ЭЦП", src)
        js = next(Path(d) / "blank.js" for d in settings.STATICFILES_DIRS if (Path(d) / "blank.js").exists())
        self.assertNotIn("не является ЭЦП", js.read_text(encoding="utf-8"))
        self.assertIn("italic", js.read_text(encoding="utf-8"))
        company = Company.objects.create(name="ТОО «Paramount Buildings»", bin="210540017144")
        self.assertTrue(pdf.letter_pdf(company, "1", "22.11.2026", "А", "Т", ["П"], sign=True, seal=True,
                                       executor="И. И.", executor_phone="+7700").startswith(b"%PDF"))

    def test_order_form_builds_preview_from_its_own_blank(self):
        html = self.client.get(reverse("docflow_new", args=["order"])).content.decode()
        self.assertIn('id="pbBlankData"', html)
        self.assertIn(f'data-docx-src="{self.order_tpl.file.url}"', html)
        self.assertIn('data-blank="order"', html)
        self.assertIn("pbOrderCanvas", html)

    def test_letter_generator_previews_real_blank_not_sample(self):
        from django.core.files.base import ContentFile
        tpl = Template.objects.create(name="Бланк письма", code="BLANK-MAIN", category="letter", is_letterhead=True)
        tpl.file.save("p.docx", ContentFile(self.letter_blank))
        sample = Document.objects.create(kind="outgoing", title="Чужое письмо", template=tpl, doc_date=date.today())
        sample.file.save("ishod-sample.pdf", ContentFile(b"%PDF"))
        html = self.client.get(reverse("docflow_letter")).content.decode()
        self.assertIn('id="gCanvas"', html)
        self.assertIn(f'data-docx-src="{tpl.file.url}"', html)
        self.assertNotIn(sample.file.url, html)  # скачивается созданное письмо, а не пример из журнала


class ObjectPickerTests(TestCase):
    """Выбор объекта в шапке рядом с логотипом."""

    @classmethod
    def setUpTestData(cls):
        from objects.models import ConstructionObject
        cls.user = get_user_model().objects.create_superuser("boss", password="pass12345")
        cls.o1 = ConstructionObject.objects.create(code="AST-01", name="ЖК «Атлант»", city="Астана")
        cls.o2 = ConstructionObject.objects.create(code="ALA-03", name="БЦ «Алатау»", city="Алматы")
        Document.objects.create(kind="incoming", title="Письмо по Атланту", construction_object=cls.o1)
        Document.objects.create(kind="incoming", title="Письмо по Алатау", construction_object=cls.o2)

    def setUp(self):
        self.client.force_login(self.user)

    def test_picker_in_header_on_every_page(self):
        for url in [reverse("dashboard"), reverse("docflow_home"), reverse("docflow_all"),
                    reverse("company_profile"), reverse("object_list")]:
            html = self.client.get(url).content.decode()
            self.assertIn("data-objpick", html, url)
            self.assertIn("Все объекты", html, url)
            self.assertIn("ЖК «Атлант»", html, url)

    def test_modes_and_links(self):
        r = self.client.get(reverse("dashboard") + "?period=year")
        self.assertEqual(r.context["obj_pick"]["mode"], "sync")
        self.assertEqual(dict((o.pk, h) for o, h in r.context["obj_pick"]["items"])[self.o1.pk],
                         f"?period=year&object={self.o1.pk}")
        r = self.client.get(reverse("docflow_all"))
        self.assertEqual(r.context["obj_pick"]["mode"], "filter")
        r = self.client.get(reverse("object_detail", args=[self.o2.pk]))
        self.assertIn(f'data-mode="pin" data-cur="{self.o2.pk}"', r.content.decode())

    def test_documents_overview_filtered_by_object(self):
        r = self.client.get(reverse("docflow_home") + f"?object={self.o1.pk}")
        self.assertEqual(r.context["obj_pick"]["cur"], self.o1)
        self.assertEqual(r.context["kpis"][0][1], 1)
        self.assertContains(r, "Показаны документы объекта")
        self.assertEqual(self.client.get(reverse("docflow_home")).context["kpis"][0][1], 2)

    def test_static_links(self):
        from core.management.commands.build_static import Command
        html = Command.make_static('<a href="/documents/?object=3">x</a>', "/documents/", "/documents/")
        self.assertIn('href="../documents/object/3/"', html)


@override_settings(MEDIA_ROOT=MEDIA)
class SamplesAndNumberingTests(TestCase):
    """Образцы подписи и печати (PNG с прозрачным фоном), номер бланка и регистрация каждого документа."""

    @classmethod
    def setUpTestData(cls):
        from pathlib import Path

        from django.core.files.base import ContentFile
        cls.user = get_user_model().objects.create_superuser("boss3", password="pass12345")
        cls.director = Employee.objects.create(full_name="Балтаев Нурбек Шарипжанұлы",
                                               position=Position.objects.create(name="Директор"))
        cls.company = Company.objects.create(name="ТОО «Paramount Buildings»", bin="210540017144",
                                             director=cls.director)
        Journal.objects.create(name="Приказы", kind="order", suffix="ОД", use_year=False, digits=1)
        Journal.objects.create(name="Исходящие", kind="outgoing", prefix="ИСХ", digits=4)
        blanks = Path(__file__).resolve().parent / "blanks"
        cls.letter_tpl = Template.objects.create(name="Бланк письма", code="BLANK-MAIN", category="letter",
                                                 is_letterhead=True)
        cls.letter_tpl.file.save("p.docx", ContentFile((blanks / "paramount-blank-pismo.docx").read_bytes()))
        cls.order_tpl = Template.objects.create(name="Бланк приказа", code="BLANK-ORD", category="order",
                                                is_letterhead=True)
        cls.order_tpl.file.save("o.docx", ContentFile((blanks / "paramount-blank-prikaz.docx").read_bytes()))

    def setUp(self):
        self.client.force_login(self.user)

    @staticmethod
    def png(transparent=True, fmt="PNG"):
        import io

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image, ImageDraw
        img = Image.new("RGBA" if transparent else "RGB", (60, 30), (0, 0, 0, 0) if transparent else "white")
        img.paste((36, 74, 170, 255) if transparent else (36, 74, 170), (10, 10, 50, 20))
        buf = io.BytesIO()
        img.save(buf, fmt)
        return SimpleUploadedFile("s." + fmt.lower(), buf.getvalue(), content_type="image/" + fmt.lower())

    def upload(self, kind, f, owner=None, pk=None):
        url = reverse("docflow_seal_edit", args=[pk]) if pk else reverse("docflow_seal_new")
        return self.client.post(url, {"name": f"Образец {kind}", "kind": kind, "owner": owner.pk if owner else "",
                                      "is_active": "on", "image": f})

    def test_only_transparent_png_is_accepted(self):
        r = self.upload("seal", self.png(transparent=False))
        self.assertEqual(r.status_code, 200)
        self.assertIn("прозрачн", r.content.decode())
        r = self.upload("seal", self.png(transparent=False, fmt="JPEG"))
        self.assertIn("Нужен файл PNG", r.content.decode())
        self.assertFalse(Seal.objects.exists())
        r = self.upload("seal", self.png())
        self.assertEqual(r.status_code, 302)
        seal = Seal.objects.get()
        self.assertEqual(seal.image_version, 1)
        r = self.upload("seal", self.png(), pk=seal.pk)  # замена образца
        seal.refresh_from_db()
        self.assertEqual(seal.image_version, 2)
        self.assertEqual(SealUsage.objects.filter(seal=seal, action="update").count(), 2)

    def test_letter_gets_blank_number_and_samples_in_pdf_and_docx(self):
        import io
        import zipfile
        self.upload("signature", self.png(), owner=self.director)
        self.upload("seal", self.png())
        seal = Seal.objects.get(kind="seal")
        r = self.client.post(reverse("docflow_letter"), {
            "template": self.letter_tpl.pk, "addressee": "Директору ТОО «Тест»", "subject": "О проверке",
            "body": "Текст", "sign_mode": "both", "seal": seal.pk, "signer": self.director.pk})
        self.assertEqual(r.status_code, 302)
        doc = Document.objects.get(kind="outgoing")
        self.assertEqual(doc.blank_number, "000001")
        self.assertTrue(doc.number.startswith("07-02/ИСХ-"), doc.number)  # индекс дела / номер
        docx = doc.files.get(name__endswith=".docx")
        z = zipfile.ZipFile(io.BytesIO(docx.file.read()))
        self.assertIn("word/media/pb-sign.png", z.namelist())
        self.assertIn("word/media/pb-seal.png", z.namelist())
        xml = z.read("word/document.xml").decode()
        self.assertIn("000001", xml)
        self.assertIn('r:embed="rIdPbSign"', xml)
        self.assertIn("pb-sign.png", z.read("word/_rels/document.xml.rels").decode())
        self.assertTrue(SealUsage.objects.filter(document=doc, seal__kind="signature").exists())

    def test_order_is_registered_on_create_and_signed_with_samples(self):
        self.upload("signature", self.png(), owner=self.director)
        self.upload("seal", self.png())
        self.client.post(reverse("docflow_new", args=["order"]), {
            "title": "Первый", "doc_date": "2026-11-22", "summary": "1. Пункт.", "priority": "normal",
            "signer": self.director.pk})
        self.client.post(reverse("docflow_new", args=["order"]), {
            "title": "Второй", "doc_date": "2026-11-22", "summary": "1. Пункт.", "priority": "normal",
            "signer": self.director.pk})
        first, second = Document.objects.filter(kind="order").order_by("pk")
        self.assertEqual((first.number, second.number), ("01-03/1-ОД", "01-03/2-ОД"))  # индекс дела / номер
        self.assertEqual(first.case.index, "01-03")
        self.assertEqual((first.blank_number, second.blank_number), ("000001", "000002"))
        self.assertFalse(SealUsage.objects.filter(document=first).exists())  # до подписи образцов нет
        for code in ("to_approval", "approve", "sign"):  # маршрут: согласование -> подпись
            self.client.post(reverse("docflow_action", args=[first.pk]), {"action": code})
        first.refresh_from_db()
        self.assertEqual(first.blank_number, "000001")  # перевыпуск — на том же бланке
        self.assertEqual(SealUsage.objects.filter(document=first, action="use").count(), 2)
        blank_j = Journal.objects.get(kind="blank")
        html = self.client.get(reverse("docflow_journal", args=[blank_j.pk])).content.decode()
        self.assertIn("000002", html)
        self.assertIn("1-ОД", html)


class StampPlacementTests(TestCase):
    """Подпись и печать: утверждённые образцы компании и места, выбранные в предпросмотре."""

    def test_stamp_from_post_keeps_only_valid_boxes(self):
        from .views import stamp_from_post
        st = stamp_from_post({"marks": '{"seal": [100, 900, 250, 252], "sign": [1, 2], "x": [1, 2, 3, 4]}'})
        self.assertEqual(st, {"sign": True, "seal": True, "boxes": {"seal": [100.0, 900.0, 250.0, 252.0]}})
        self.assertEqual(stamp_from_post({"marks": "oops", "stamp_form": "1", "use_seal": "1"}),
                         {"sign": False, "seal": True, "boxes": {}})

    def test_bundled_samples_for_director_only(self):
        from . import services
        director = Employee.objects.create(full_name="Балтаев Нурбек Шарипжанұлы")
        self.assertTrue(services.sign_png(director).startswith(b"\x89PNG"))
        self.assertIsNone(services.sign_png(Employee.objects.create(full_name="Иванов Иван")))
        self.assertTrue(services.seal_png().startswith(b"\x89PNG"))

    def test_pdf_and_docx_put_seal_where_chosen(self):
        import io
        import zipfile
        from pathlib import Path

        from PIL import Image, ImageDraw

        from . import blank_docx, pdf, services
        company = Company.objects.create(name="ТОО «Paramount Buildings»", bin="210540017144")
        seal = services.seal_png()
        box = {"seal": [100, 200, 250, 250]}
        self.assertTrue(pdf.order_pdf(company, "1", "01.12.2026", "Т", "", ["П"], "Директор", "Б", sign=False,
                                      seal=True, seal_img=seal, boxes=box).startswith(b"%PDF"))
        page = Image.new("RGB", (pdf.W, pdf.H), "white")  # лист PDF рисуется так же
        pdf._sign_and_seal(page, ImageDraw.Draw(page), pdf.M, 1300, company, False, True, seal_img=seal, boxes=box)
        blue = lambda box: any(b > r + 40 for r, g, b in page.crop(box).getdata())  # noqa: E731
        self.assertTrue(blue((100, 200, 350, 450)))  # печать в выбранном квадрате
        self.assertFalse(blue((pdf.M + 205, 1185, pdf.M + 455, 1435)))  # а не на обычном месте у строки подписи
        blank = (Path(__file__).resolve().parent / "blanks" / "paramount-blank-prikaz.docx").read_bytes()
        xml = zipfile.ZipFile(io.BytesIO(blank_docx.order_docx(blank, number="1", date_text="", title="Т", basis="",
                                                               points=["П"], seal_png=seal, boxes=box))
                              ).read("word/document.xml").decode()
        self.assertIn('<wp:positionV relativeFrom="page"><wp:posOffset>', xml)


@override_settings(MEDIA_ROOT=MEDIA)
class UniversalAndExecutorTests(TestCase):
    """Универсальный документ (с бланком или без, подпись и печать по выбору) и выбор исполнителя."""

    @classmethod
    def setUpTestData(cls):
        from pathlib import Path

        from django.core.files.base import ContentFile
        cls.user = get_user_model().objects.create_superuser("boss4", password="pass12345", last_name="Балтаев")
        cls.director = Employee.objects.create(full_name="Балтаев Нурбек Шарипжанұлы",
                                               position=Position.objects.create(name="Директор"))
        cls.worker = Employee.objects.create(full_name="Абдужаббаров Максадбек Хусанович", phone="+7 700 111 22 33")
        Company.objects.create(name="ТОО «Paramount Buildings»", bin="210540017144", director=cls.director)
        Journal.objects.create(name="Внутренние", kind="internal", prefix="ВН", digits=4)
        Journal.objects.create(name="Исходящие", kind="outgoing", prefix="ИСХ", digits=4)
        Journal.objects.create(name="Приказы", kind="order", suffix="ОД", use_year=False, digits=1)
        nomenclature.load(CaseFile)
        blanks = Path(__file__).resolve().parent / "blanks"
        cls.letter_tpl = Template.objects.create(name="Бланк письма", code="BLANK-MAIN", category="letter",
                                                 is_letterhead=True)
        cls.letter_tpl.file.save("p.docx", ContentFile((blanks / "paramount-blank-pismo.docx").read_bytes()))

    def setUp(self):
        self.client.force_login(self.user)

    def post(self, **extra):
        data = {"letterhead": "blank", "title": "Справка", "doc_date": "2026-12-05",
                "summary": "Настоящим подтверждаем.\nВторой абзац.", "author": self.worker.pk, "stamp_form": "1",
                **extra}
        return self.client.post(reverse("docflow_new", args=["universal"]), data)

    def docx_xml(self, doc):
        import io
        import zipfile
        f = doc.files.get(file__endswith=".docx")
        with f.file.open("rb") as fh:
            z = zipfile.ZipFile(io.BytesIO(fh.read()))
        return z.read("word/document.xml").decode()

    def test_universal_in_create_menu_and_header_button(self):
        html = self.client.get(reverse("docflow_home")).content.decode()
        url = reverse("docflow_new", args=["universal"])
        self.assertGreaterEqual(html.count(f'href="{url}"'), 2)  # кнопка в шапке и пункт в «Создать»
        self.assertIn("Универсальный документ", html)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        page = r.content.decode()
        self.assertIn('data-blank="universal"', page)
        self.assertIn('name="letterhead"', page)
        self.assertEqual(r.context["form"].fields["author"].label, "Исполнитель")

    def test_universal_on_blank_with_sign_and_seal(self):
        r = self.post(use_sign="1", use_seal="1")
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        doc = Document.objects.get(kind="universal")
        self.assertTrue(doc.number.startswith("01-07/ВН-"), doc.number)
        self.assertEqual(doc.template, self.letter_tpl)
        self.assertTrue(doc.blank_number)
        self.assertEqual(doc.stamp["blank"], True)
        self.assertTrue(doc.stamp["sign"] and doc.stamp["seal"])
        self.assertEqual(doc.status, "signed")
        self.assertEqual(doc.author, self.worker)
        self.assertEqual(sorted(f.file.name.rsplit(".", 1)[1] for f in doc.files.all()), ["docx", "pdf"])
        xml = self.docx_xml(doc)
        self.assertIn("Исп: Абдужаббаров М. Х.", xml)
        self.assertIn("pb-seal", xml)
        self.assertIn("<w:headerReference", xml)

    def test_universal_without_blank_and_without_marks(self):
        r = self.post(letterhead="plain")
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        doc = Document.objects.get(kind="universal")
        self.assertEqual(doc.stamp["blank"], False)
        self.assertFalse(doc.stamp["sign"] or doc.stamp["seal"])
        self.assertEqual(doc.blank_number, "")
        self.assertIsNone(doc.template)
        self.assertEqual(doc.status, "registered")
        self.assertFalse(doc.seal_usages.exists())
        xml = self.docx_xml(doc)
        self.assertNotIn("<w:headerReference", xml)  # без шапки бланка
        self.assertNotIn("pb-seal", xml)
        self.assertIn("Исп: Абдужаббаров М. Х.", xml)
        page = self.client.get(reverse("docflow_detail", args=[doc.pk])).content.decode()
        self.assertIn("Исполнитель", page)

    def test_executor_defaults_to_me_and_is_offered_everywhere(self):
        Employee.objects.filter(pk=self.director.pk).update(user=self.user)
        for kind in ["order", "outgoing", "internal", "contract", "universal"]:
            form = self.client.get(reverse("docflow_new", args=[kind])).context["form"]
            self.assertIn("author", form.fields, kind)
            self.assertEqual(form.fields["author"].label, "Исполнитель", kind)
            self.assertEqual(form.initial.get("author"), self.director.pk, kind)

    def test_letter_generator_uses_chosen_executor(self):
        page = self.client.get(reverse("docflow_letter")).content.decode()
        self.assertIn('name="executor"', page)
        self.client.post(reverse("docflow_letter"), {
            "template": self.letter_tpl.pk, "subject": "О графике", "body": "Текст.", "sign_mode": "none",
            "executor": self.worker.pk})
        doc = Document.objects.get(kind="outgoing")
        self.assertEqual(doc.author, self.worker)
        self.assertIn("Исп: Абдужаббаров М. Х.", self.docx_xml(doc))

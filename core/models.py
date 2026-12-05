"""Журнал действий (Audit log, ТЗ п. 26): кто, что, когда, на каком объекте, было → стало."""
import json

from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    class Action(models.TextChoices):
        CREATE = "create", "Создание"
        UPDATE = "update", "Изменение"
        DELETE = "delete", "Удаление"
        ACCEPT = "accept", "Приёмка"
        REJECT = "reject", "Отклонение"

    created_at = models.DateTimeField("Когда", auto_now_add=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="Кто", null=True, blank=True,
                             on_delete=models.SET_NULL)
    ip = models.GenericIPAddressField("IP", null=True, blank=True)
    action = models.CharField("Действие", max_length=10, choices=Action.choices)
    module = models.CharField("Раздел", max_length=60)
    object_id = models.CharField("ID записи", max_length=40)
    object_repr = models.CharField("Запись", max_length=300)
    construction_object = models.ForeignKey("objects.ConstructionObject", verbose_name="Объект", null=True,
                                            blank=True, on_delete=models.SET_NULL, related_name="history")
    changes = models.TextField("Было → стало", blank=True)
    reason = models.CharField("Причина", max_length=300, blank=True)

    class Meta:
        verbose_name = "Запись журнала"
        verbose_name_plural = "Журнал действий"
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.created_at:%d.%m.%Y %H:%M} {self.get_action_display()}: {self.object_repr}"

    @property
    def change_list(self):
        try:
            return json.loads(self.changes) if self.changes else []
        except ValueError:
            return []


class UserSetting(models.Model):
    """Настройки пользователя, которые раньше жили только в браузере: выбранный объект в шапке, фильтры и колонки
    списков, последний объект в «Доход / Расход». Хранятся в базе — не теряются при смене браузера или сервера."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="Пользователь", on_delete=models.CASCADE,
                             related_name="ui_settings")
    key = models.CharField("Настройка", max_length=120)
    value = models.JSONField("Значение", null=True, blank=True)
    updated_at = models.DateTimeField("Изменено", auto_now=True)

    class Meta:
        verbose_name = "Настройка пользователя"
        verbose_name_plural = "Настройки пользователей"
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="uniq_user_setting")]

    def __str__(self):
        return f"{self.user}: {self.key}"


class FormDraft(models.Model):
    """Черновик формы: всё, что начали заполнять, но ещё не сохранили. Пишется в базу по ходу ввода,
    после перезагрузки страницы подставляется обратно, после сохранения формы удаляется."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="Пользователь", on_delete=models.CASCADE,
                             related_name="form_drafts")
    path = models.CharField("Страница", max_length=255)
    form = models.CharField("Форма", max_length=60, default="f0")
    data = models.JSONField("Поля", default=dict)
    updated_at = models.DateTimeField("Изменено", auto_now=True)

    class Meta:
        verbose_name = "Черновик формы"
        verbose_name_plural = "Черновики форм"
        ordering = ["-updated_at"]
        constraints = [models.UniqueConstraint(fields=["user", "path", "form"], name="uniq_form_draft")]

    def __str__(self):
        return f"{self.user}: {self.path} ({self.form})"

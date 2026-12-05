"""Всё, что пользователь меняет в интерфейсе, хранится в базе, а не только в браузере:

- настройки (UserSetting): выбранный объект в шапке, фильтры и колонки списков «Документов»,
  последний объект в окне «Доход / Расход» — /api/settings/;
- черновики форм (FormDraft): начатая и не сохранённая форма пишется по ходу ввода — /api/drafts/,
  после перезагрузки страницы подставляется обратно, после успешного сохранения формы удаляется.

Обе таблицы входят в резервную копию (export_data / import_data) вместе с остальными данными.
"""
import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils.timezone import localtime
from django.views.decorators.http import require_POST

from .models import FormDraft, UserSetting

MAX_VALUE = 200_000  # байт JSON на одну настройку или черновик — защита от мусора


def _body(request):
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _too_big(value):
    return len(json.dumps(value, ensure_ascii=False)) > MAX_VALUE


@login_required
@require_POST
def settings_api(request):
    """{"key": "...", "value": <любое JSON>} — сохранить; value = null — удалить."""
    data = _body(request)
    key = str((data or {}).get("key") or "")[:120]
    if not key:
        return JsonResponse({"ok": False, "error": "Не указана настройка"}, status=400)
    value = data.get("value")
    if value is None:
        UserSetting.objects.filter(user=request.user, key=key).delete()
    elif _too_big(value):
        return JsonResponse({"ok": False, "error": "Слишком большое значение"}, status=400)
    else:
        UserSetting.objects.update_or_create(user=request.user, key=key, defaults={"value": value})
    return JsonResponse({"ok": True})


@login_required
@require_POST
def drafts_api(request):
    """{"path": "/objects/new/", "form": "f0", "data": {поле: [значения]}} — сохранить; data = null — удалить."""
    data = _body(request)
    path = str((data or {}).get("path") or "")[:255]
    form = str(data.get("form") or "f0")[:60] if data else "f0"
    if not path.startswith("/"):
        return JsonResponse({"ok": False, "error": "Не указана страница"}, status=400)
    fields = data.get("data")
    if not fields:
        FormDraft.objects.filter(user=request.user, path=path, form=form).delete()
    elif not isinstance(fields, dict) or _too_big(fields):
        return JsonResponse({"ok": False, "error": "Черновик не сохранён"}, status=400)
    else:
        FormDraft.objects.update_or_create(user=request.user, path=path, form=form, defaults={"data": fields})
    return JsonResponse({"ok": True})


def page_state(request):
    """Настройки пользователя и черновики форм этой страницы — для static/userstate.js."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return None
    settings = dict(UserSetting.objects.filter(user=user).values_list("key", "value"))
    drafts = {}
    if request.method == "GET":  # после неудачной отправки форма и так заполнена тем, что ввели
        for d in FormDraft.objects.filter(user=user, path=request.path):
            drafts[d.form] = {"data": d.data, "at": localtime(d.updated_at).isoformat(timespec="minutes")}
    return {"settings": settings, "drafts": drafts}


class DraftCleanupMiddleware:
    """Форма сохранена (POST закончился переходом на другую страницу) — её черновик больше не нужен."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.method == "POST" and response.status_code in (301, 302, 303):
            user = getattr(request, "user", None)
            if user is not None and user.is_authenticated:
                page = request.POST.get("_draft_page") or request.path
                form = request.POST.get("_draft_form")
                qs = FormDraft.objects.filter(user=user, path=page[:255])
                if form:
                    qs = qs.filter(form=form[:60])
                qs.delete()
        return response

"""
Celerity (C³): создание ноды в панели (POST /nodes при необходимости) и установка ПО (setup).
Используется Celery-task'ами; без sys.exit и без print (ошибки — в возвращаемом значении).
"""
from __future__ import annotations

import json
import re

import time

import secrets
from typing import Any, Callable, Optional, Tuple

from django.conf import settings

from bot.main.CelerityAPI import CelerityAPI
from bot.main.celerity_key_issue import _celerity_group_id
from bot.main.celerity_panel_form import save_node_obfs_via_panel
from bot.main.hysteria_tls_meta import (
    save_hysteria_tls_meta_to_server,
    try_sync_hysteria_tls_meta_after_setup,
)


from bot.main.hysteria_node_setup import (
    EXPECTED_ACL_RULE_COUNT,
    EXPECTED_HYSTERIA_PIN,
    acl_rules_of,
    acl_settings_of,
    check_port_443,
    country_iso_for_server,

    fetch_reference_geo_files,
    fetch_reference_tls,
    find_reference_hysteria_node,
    install_geo_files,
    install_shared_tls,
    node_document,
    node_is_online,
    verify_installed_pin,
)
from bot.main.node_firewall import hysteria_service_root_snippet
from bot.models import Server

_SERVER_PASSWORD_PLACEHOLDERS = frozenset(("", "<PASSWORD>"))
_DEFAULT_HYSTERIA_SNI = "bing.com"
_PIN_LINE = re.compile(r"HYSTERIA_PIN_SHA256=([0-9A-Fa-f]{64})")


_OBFS_SALAMANDER_LINE = re.compile(
    r"(?im)^\s*type:\s*[\"']?salamander[\"']?\s*(?:#.*)?$"
)

# Второй setup запускается, когда cert.pem уже есть. Скрипт идёт до
# перезапуска: снова кладёт drop-in User=root и печатает pin.
# Первая установка pin снять не может — сертификат появляется после initScript.
HYSTERIA_PIN_INIT_SCRIPT = hysteria_service_root_snippet() + """
if [ -f /etc/hysteria/key.pem ] && [ -r /etc/hysteria/key.pem ]; then
  echo "HYSTERIA_KEY_READABLE"
else
  echo "HYSTERIA_KEY_NOT_READABLE"
  ls -la /etc/hysteria >&2 || true
fi
if [ -f /etc/hysteria/cert.pem ]; then
  pin="$(openssl x509 -in /etc/hysteria/cert.pem -outform DER | sha256sum | awk '{print $1}')"
  echo "HYSTERIA_PIN_SHA256=${pin}"
else
  echo "HYSTERIA_CERT_MISSING"
fi
"""


def new_salamander_password() -> str:
    """16 символов, как просили для obfs. В лог этот пароль не пишется."""
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    return "".join(secrets.choice(alphabet) for _ in range(16))


def _flag_from_country_name_for_app(name: Optional[str]) -> str:
    if not name:
        return ""
    s = name.rstrip()
    if not s:
        return ""
    if len(s) >= 2:
        o2, o1 = ord(s[-2]), ord(s[-1])
        if 0x1F1E6 <= o2 <= 0x1F1FF and 0x1F1E6 <= o1 <= 0x1F1FF:
            return s[-2:]
    return s[-1]


def _flag_emoji_for_server(server: Server) -> str:
    country = getattr(server, "country", None)
    if country is None:
        return ""
    return _flag_from_country_name_for_app(
        getattr(country, "name_for_app", None) or ""
    )


def resolve_celerity_node_sni() -> str:
    """SNI маскировки Hysteria. Пустая настройка — bing.com."""
    raw = getattr(settings, "CELERITY_NODE_SNI", None)
    sni = str(raw).strip() if raw else ""
    return sni or _DEFAULT_HYSTERIA_SNI


def django_ssh_looks_weak(server: Server) -> bool:
    pwd = (server.password or "").strip()
    return not pwd or pwd in _SERVER_PASSWORD_PLACEHOLDERS


def build_celerity_node_payload(
    server: Server,
    group_id: str,
    node_type: str,
    obfs_password: str = "",
) -> dict:
    ip = (server.ip_address or "").strip()
    if not ip:
        raise ValueError("У Server пустой ip_address")
    name = (server.hosting or "").strip() or f"server-{server.pk}-{ip}"

    ssh_user = (server.user or "root").strip() or "root"
    ssh_password = (server.password or "").strip()
    key_pem = (getattr(settings, "CELERITY_SSH_PRIVATE_KEY", None) or "").strip()

    if ssh_password in _SERVER_PASSWORD_PLACEHOLDERS:
        ssh_password = ""
    if not ssh_password and not key_pem:
        raise ValueError(
            f"Нужен SSH пароль в Server.password или PEM в CELERITY_SSH_PRIVATE_KEY (pk={server.pk})"
        )

    ssh_obj: dict = {
        "port": int(getattr(settings, "CELERITY_SSH_PORT", None) or 22),
        "username": ssh_user,
    }
    if ssh_password:
        ssh_obj["password"] = ssh_password
    if key_pem:
        ssh_obj["privateKey"] = key_pem

    flag = _flag_emoji_for_server(server)

    body: dict = {
        "type": node_type,
        "name": name,
        "ip": ip,
        "port": int(getattr(settings, "CELERITY_NODE_PORT", None) or 443),
        "groups": [group_id],
        "ssh": ssh_obj,
    }
    if flag:
        body["flag"] = flag
    # domain включает ACME в панели и сертификат перестаёт быть self-signed CN=bing.com.
    dom = (getattr(settings, "CELERITY_NODE_DOMAIN", None) or "").strip()
    if dom:
        body["domain"] = dom
    body["sni"] = resolve_celerity_node_sni()
    body["port"] = 443
    body["portRange"] = "443"
    body["subscriptionVariants"] = "tls"
    body["useTlsFiles"] = True
    country = country_iso_for_server(server)
    if country:
        body["country"] = country
    if obfs_password:
        # POST /nodes поле obfs может отбросить. Тогда его допишет save_hysteria_salamander.
        body["obfs"] = {"type": "salamander", "password": obfs_password}
    return body


def create_celerity_node_or_find(
    api: CelerityAPI,
    server: Server,
    group_id: str,
    node_type: str,
    ip: str,
    obfs_password: str = "",
) -> Tuple[bool, str, Any]:
    try:
        body = build_celerity_node_payload(
            server, group_id, node_type, obfs_password=obfs_password
        )
    except ValueError as e:
        return False, "", str(e)

    ok_c, res_c = api.create_node(body)
    if ok_c and isinstance(res_c, dict):
        nid = CelerityAPI._extract_group_id(res_c)
        if nid:
            return True, nid, None
        ok_f, nid2 = api.find_node_id_by_ip(ip, node_type)
        if ok_f:
            return True, nid2, None
        return False, "", "create OK, но нет _id в ответе и find не удался"

    err_text = res_c
    if isinstance(res_c, dict):
        err_text = res_c.get("error", res_c)
        if isinstance(err_text, str) and "already exists" in err_text.lower():
            ok_f, nid2 = api.find_node_id_by_ip(ip, node_type)
            if ok_f:
                return True, nid2, None
            return False, "", f"duplicate but find failed: {nid2!r}"

    return False, "", res_c

def flatten_setup_logs(data: Any) -> str:
    if isinstance(data, dict):
        logs = data.get("logs")
        if isinstance(logs, list):
            return "\n".join(str(item) for item in logs)
        if isinstance(logs, str):
            return logs
    return "" if data is None else str(data)


def pin_sha256_from_setup_logs(data: Any) -> str:
    match = _PIN_LINE.search(flatten_setup_logs(data))
    return match.group(1).upper() if match else ""


def ensure_celerity_node_sni(api: CelerityAPI, node_id: str, sni: str) -> Tuple[bool, Any]:
    """PUT только sni: панель не затирает ssh и остальные поля."""
    return api.update_node(node_id, {"sni": sni})


def mark_server_c3_activated(server: Server) -> None:
    server.is_c3celeryty_activated = True
    server.save(update_fields=["is_c3celeryty_activated"])


def remember_hysteria_sni(server: Server, sni: str, emit: Optional[Callable[[str, str], None]] = None) -> bool:
    """Пишет SNI в Server сразу, не дожидаясь pin. Пустой pin при этом не затирает."""
    sni = (sni or "").strip()
    if not sni:
        return False
    server.hysteria_tls_sni = sni
    save = getattr(server, "save", None)
    if not callable(save):
        return True
    try:
        save(update_fields=["hysteria_tls_sni"])
    except Exception as exc:
        if emit:
            emit("ERROR", f"Не удалось записать Hysteria TLS SNI в карточку сервера: {exc}")
        return False
    return True


def _save_pin_from_logs(
    server: Server,
    data: Any,
    sni: str,
    emit: Optional[Callable[[str, str], None]] = None,
) -> str:
    pin = pin_sha256_from_setup_logs(data)
    if not pin:
        return ""
    try:
        save_hysteria_tls_meta_to_server(server, pin=pin, sni=sni)
    except Exception as exc:
        if emit:
            emit(
                "ERROR",
                f"Отпечаток сертификата прочитан, но в карточку сервера не записался: {exc}",
            )
        return ""
    if emit:
        emit("INFO", "В карточку сервера записаны Hysteria TLS SNI и pinSHA256.")
    return pin


def _hysteria_setup_reached(logs_text: str) -> bool:
    """Панель дошла до сервера, даже если служба потом не поднялась."""
    text = (logs_text or "").lower()
    return any(
        marker in text
        for marker in (
            "hysteria",
            "key.pem",
            "cert.pem",
            "systemd",
            "setup completed",
            "ssh connected",
        )
    )


def hysteria_restart_looks_failed(logs_text: str) -> bool:
    """
    systemctl status после restart. Старый FATAL в journalctl не считается,
    если текущее состояние — active (running).
    """
    text = logs_text or ""
    if "Active: active (running)" in text or "server up and running" in text:
        return False
    if "Active:" in text or "permission denied" in text.lower():
        return True
    return False


def _pull_pin_via_panel_setup(
    api: CelerityAPI,
    node_id: str,
    server: Server,
    sni: str,
    emit: Callable[[str, str], None],
) -> Tuple[str, bool]:
    """
    Короткий setup: права на key.pem, pinSHA256, затем панель перезапускает hysteria-server.
    Returns (pin, restart_failed).
    """
    ok_put, err_put = api.update_node(node_id, {"initScript": HYSTERIA_PIN_INIT_SCRIPT})
    if not ok_put:
        emit(
            "WARNING",
            f"Не удалось отправить на сервер команду снятия отпечатка сертификата: {err_put!r}",
        )
        return "", False
    emit("INFO", "Выставляю права на ключ и перезапускаю службу Hysteria.")
    ok_pin, data_pin = api.setup_node(
        node_id,
        data={
            "installHysteria": False,
            "setupPortHopping": False,
            "restartService": True,
        },
        request_timeout=180,
    )
    logs_text = flatten_setup_logs(data_pin)
    api.update_node(node_id, {"initScript": ""})
    pin = _save_pin_from_logs(server, data_pin, sni, emit)
    if not ok_pin and "Active: active (running)" not in logs_text and "server up and running" not in logs_text:
        emit(
            "WARNING",
            "Повторный запуск Hysteria панель не засчитала успешным. "
            "SNI и отпечаток из журнала всё равно записываю в карточку сервера.",
        )
        return pin, True
    if "HYSTERIA_KEY_NOT_READABLE" in logs_text or hysteria_restart_looks_failed(logs_text):
        emit(
            "ERROR",
            "Hysteria не может прочитать ключ сертификата, служба после перезапуска не поднялась.",
        )
        return pin, True
    if "HYSTERIA_KEY_READABLE" in logs_text or "active (running)" in logs_text:
        emit("INFO", "Служба Hysteria запущена, ключ сертификата ей доступен.")
    return pin, False



def _node_document(payload: Any) -> dict:
    if isinstance(payload, dict) and isinstance(payload.get("node"), dict):
        return payload["node"]
    return payload if isinstance(payload, dict) else {}


def _node_obfs(payload: Any) -> Tuple[str, str]:
    obfs = _node_document(payload).get("obfs")
    if not isinstance(obfs, dict):
        return "", ""
    return str(obfs.get("type") or "").strip().lower(), str(obfs.get("password") or "").strip()


def _node_obfs_password(payload: Any) -> str:
    kind, password = _node_obfs(payload)
    if kind != "salamander" or not password:
        return ""
    return password


def generated_config_has_salamander(body: Any) -> bool:
    """В собранном конфиге есть блок обфускации Salamander, не просто слово в комментарии."""
    if isinstance(body, dict):
        text = json.dumps(body, ensure_ascii=False)
    else:
        text = str(body or "")
    if _OBFS_SALAMANDER_LINE.search(text):
        return True
    lowered = text.lower().replace("\\n", "\n").replace("\\r", "")
    if '"type": "salamander"' in lowered or "'type': 'salamander'" in lowered:
        return True
    return _OBFS_SALAMANDER_LINE.search(lowered) is not None


def _push_node_config(api: CelerityAPI, node_id: str, emit: Callable[[str, str], None]) -> Tuple[bool, str]:
    last = "Панель не ответила на отправку конфига"
    for attempt in range(1, 4):
        ok_cfg, err_cfg = api.update_node_config(node_id)
        if ok_cfg:
            return True, ""
        last = f"Не удалось отправить конфиг на сервер: {err_cfg!r}"[:1200]
        ok_node, node_payload = api.get_node(node_id)
        last_error = ""
        if ok_node:
            last_error = str(node_document(node_payload).get("lastError") or "").strip()
        if last_error:
            last = (last + f" Панель: {last_error}")[:1500]
        emit("DEBUG", f"{last}. Попытка {attempt} из 3.")
        if attempt < 3:
            time.sleep(5)
    return False, last


def _acl_snapshot(payload: Any) -> Tuple[list, str]:
    doc = _node_document(payload)
    geosite = str(acl_settings_of(doc).get("geosite") or "")
    return acl_rules_of(doc), geosite


def _acl_unchanged(before: Any, after: Any) -> bool:
    return _acl_snapshot(before) == _acl_snapshot(after)


def save_hysteria_salamander(
    api: CelerityAPI,
    node_id: str,
    emit: Callable[[str, str], None],
    password: str = "",
) -> Tuple[bool, str]:
    """
    Записывает obfs salamander в карточку ноды. На сервер конфиг не отправляет.

    Уже заданный пароль не меняется и в лог не попадает.
    API это поле молча выбрасывает, поэтому при пустом ответе GET идёт форма панели.
    Запись нужна до установки: иначе Hysteria собирает конфиг без обфускации,
    а поздний пуш панель часто затирает.
    """
    ok, node = api.get_node(node_id)
    if not ok:
        detail = (
            "Не удалось прочитать ноду в панели перед записью обфускации. "
            "Проверьте, что панель Celerity открывается и у API-ключа есть право менять ноды. "
            "Затем запустите инициализацию снова."
        )
        emit("ERROR", detail)
        return False, detail
    if _node_obfs_password(node):
        emit("INFO", "Обфускация Salamander уже включена. Пароль не меняю и в лог не пишу.")
        return True, "obfs salamander уже задан"

    password = password or new_salamander_password()
    ok_put, _err = api.update_node(
        node_id,
        {"obfs": {"type": "salamander", "password": password}},
    )
    if not ok_put:
        detail = (
            "Панель отклонила запись обфускации. "
            "Откройте ноду в Celerity, включите Salamander и нажмите «Настроить сервер». "
            "Потом снимите галку Celerity у этого сервера в админке и запустите инициализацию снова."
        )
        emit("ERROR", detail)
        return False, detail
    ok_check, node_after = api.get_node(node_id)
    if ok_check and _node_obfs_password(node_after):
        emit("INFO", "Обфускация Salamander записана в карточку ноды.")
        return True, "obfs salamander записан"

    emit(
        "INFO",
        "Обычный запрос к панели обфускацию не сохраняет: этого поля нет в списке разрешённых. "
        "Записываю её через форму панели, тем же способом, что и кнопка сохранения ноды.",
    )
    ok_form, form_detail = save_node_obfs_via_panel(node_id, node, password)
    if not ok_form:
        emit("ERROR", form_detail)
        return False, form_detail
    # Форма сама кэш не обещает сбросить так же, как POST /nodes. PUT country это делает.
    country = str(_node_document(node).get("country") or "")
    if country:
        api.update_node(node_id, {"country": country})
    ok_check, node_after = api.get_node(node_id)
    if ok_check and not _acl_unchanged(node, node_after):
        detail = (
            "Форма панели сохранила обфускацию, но список ACL изменился. "
            "Ноду в выдачу не включаю."
        )
        emit("ERROR", detail)
        return False, detail
    if not (ok_check and _node_obfs_password(node_after)):
        detail = (
            "Форма панели ответила без ошибки, но при повторном чтении обфускации нет. "
            "Откройте ноду в Celerity, включите Salamander, сохраните карточку и нажмите «Настроить сервер». "
            "Затем снимите галку Celerity у этого сервера и запустите инициализацию снова."
        )
        emit("ERROR", detail)
        return False, detail
    emit("INFO", "Обфускация Salamander записана в карточку ноды через форму панели.")
    return True, "obfs salamander записан"


def confirm_hysteria_salamander_pushed(
    api: CelerityAPI,
    node_id: str,
    emit: Callable[[str, str], None],
) -> Tuple[bool, str]:
    """Отправляет конфиг на сервер и проверяет, что панель собрала его уже с Salamander."""
    ok_cfg, err_cfg = _push_node_config(api, node_id, emit)
    if not ok_cfg:
        detail = (
            f"{err_cfg}. Карточка ноды с обфускацией уже сохранена, на сервер конфиг не ушёл. "
            "Подождите минуту и запустите инициализацию снова: сервер мог быть занят установкой. "
            "Если повтор не поможет, откройте ноду в Celerity и нажмите «Настроить сервер»."
        )
        emit("ERROR", detail)
        return False, detail

    read_config = getattr(api, "get_node_config", None)
    if not callable(read_config):
        return _confirm_salamander_on_node(api, node_id, emit)
    ok_text, body = read_config(node_id)
    if ok_text and generated_config_has_salamander(body):
        emit("INFO", "В конфиге, который панель собрала для сервера, есть обфускация Salamander.")
        return True, "конфиг содержит salamander"
    if ok_text:
        detail = (
            "Панель собрала конфиг без обфускации Salamander. "
            "В карточке ноды она не включена так, как её читает панель, поэтому на сервер ушёл бы обычный конфиг. "
            "Откройте ноду в Celerity, выберите Salamander, сохраните и нажмите «Настроить сервер». "
            "Затем снимите галку Celerity у этого сервера в админке и запустите инициализацию снова."
        )
        emit("ERROR", detail)
        return False, detail
    emit(
        "INFO",
        "Текст конфига отдельно прочитать не удалось. Проверяю карточку ноды: "
        "без Salamander в ней сервер в выдачу не попадёт.",
    )
    return _confirm_salamander_on_node(api, node_id, emit)


def _confirm_salamander_on_node(
    api: CelerityAPI,
    node_id: str,
    emit: Callable[[str, str], None],
) -> Tuple[bool, str]:
    ok_check, node_after = api.get_node(node_id)
    if ok_check and _node_obfs_password(node_after):
        emit("INFO", "Панель подтвердила обфускацию Salamander в карточке ноды.")
        return True, "obfs salamander подтверждён"
    kind, _password = _node_obfs(node_after if ok_check else {})
    detail = (
        "Панель не сохранила обфускацию"
        + (f": в ответе тип «{kind or 'пусто'}»." if ok_check else ".")
        + " Откройте ноду в Celerity, включите Salamander и нажмите «Настроить сервер»."
    )
    emit("ERROR", detail)
    return False, detail


def ensure_hysteria_salamander(
    api: CelerityAPI,
    node_id: str,
    emit: Callable[[str, str], None],
) -> Tuple[bool, str]:
    """Записывает salamander и сразу отправляет конфиг. Для установки ноды используйте два шага отдельно."""
    ok, detail = save_hysteria_salamander(api, node_id, emit)
    if not ok:
        return False, detail
    return confirm_hysteria_salamander_pushed(api, node_id, emit)


def _rollback_created_node(api, node_id: str, created: bool, emit) -> None:
    """Удаляет только ноду, созданную в этом запуске. Чужие ноды не трогает."""
    if not created or not node_id:
        return
    ok, detail = api.delete_node(node_id)
    if ok:
        emit("INFO", "Установка не удалась. Нода, созданная в этом запуске, удалена из панели.")
        return
    disable = getattr(api, "disable_node", None)
    if callable(disable):
        disabled, disable_detail = disable(node_id)
        if disabled:
            emit("INFO", "Удалить новую ноду не удалось, она помечена неактивной.")
            return
        emit("ERROR", f"Новую ноду не удалось ни удалить, ни выключить: {disable_detail!r}"[:500])
        return
    emit("ERROR", f"Новую ноду не удалось удалить: {detail!r}"[:500])


def _apply_reference_acl(api, node_id: str, reference: dict, emit) -> Tuple[bool, str]:
    rules = acl_rules_of(reference)
    acl = dict(acl_settings_of(reference))
    if len(rules) != EXPECTED_ACL_RULE_COUNT:
        detail = f"У эталона ACL из {len(rules)} правил, нужно {EXPECTED_ACL_RULE_COUNT}."
        emit("ERROR", detail)
        return False, detail
    ok, err = api.update_node(node_id, {"acl": acl, "aclRules": rules})
    if not ok:
        detail = f"Не удалось записать ACL эталона: {err!r}"[:500]
        emit("ERROR", detail)
        return False, detail
    ok_get, payload = api.get_node(node_id)
    saved = acl_rules_of(node_document(payload) if ok_get else {})
    saved_geo = str(acl_settings_of(node_document(payload) if ok_get else {}).get("geosite") or "")
    want_geo = str(acl.get("geosite") or "")
    if saved != rules or saved_geo != want_geo:
        detail = "После записи ACL на ноде не совпал с эталоном."
        emit("ERROR", detail)
        return False, detail
    emit("INFO", f"ACL записан: {EXPECTED_ACL_RULE_COUNT} правил, как на эталонной ноде.")
    return True, ""


def _apply_country_and_flag(api, node_id: str, server: Server, emit) -> Tuple[bool, str]:
    country = country_iso_for_server(server)
    flag = _flag_emoji_for_server(server)
    if not country or not flag:
        detail = "У сервера нет страны или флага. Заполните страну в карточке и запустите снова."
        emit("ERROR", detail)
        return False, detail
    ok, err = api.update_node(node_id, {"country": country, "flag": flag})
    if not ok:
        detail = f"Не удалось записать страну и флаг: {err!r}"[:500]
        emit("ERROR", detail)
        return False, detail
    ok_get, payload = api.get_node(node_id)
    doc = node_document(payload) if ok_get else {}
    if str(doc.get("flag") or "") != flag:
        password = _node_obfs_password(doc)
        if not password:
            detail = "Флаг не записался, и у ноды ещё нет пароля obfs для формы панели."
            emit("ERROR", detail)
            return False, detail
        before = doc
        doc = dict(doc)
        doc["flag"] = flag
        doc["country"] = country
        ok_form, form_detail = save_node_obfs_via_panel(node_id, doc, password)
        if not ok_form:
            emit("ERROR", form_detail)
            return False, form_detail
        api.update_node(node_id, {"country": country})
        ok_get, payload = api.get_node(node_id)
        doc = node_document(payload) if ok_get else {}
        if not _acl_unchanged(before, doc):
            detail = "Запись флага через форму сбросила ACL. Ноду не активирую."
            emit("ERROR", detail)
            return False, detail
    if str(doc.get("country") or "").upper() != country or str(doc.get("flag") or "") != flag:
        detail = "После записи в карточке ноды нет country или flag."
        emit("ERROR", detail)
        return False, detail
    emit("INFO", f"В карточке ноды записаны country={country} и флаг.")
    return True, ""


def _node_ready_snapshot(api, node_id: str) -> Tuple[bool, dict, str]:
    ok, payload = api.get_node(node_id)
    if not ok:
        return False, {}, f"Не удалось прочитать ноду: {payload!r}"[:400]
    return True, node_document(payload), ""


def bootstrap_celerity_for_server(
    server: Server,
    *,
    api: Optional[CelerityAPI] = None,
    node_type: str = "hysteria",
    setup_timeout: int = 300,
    log_fn: Optional[Callable[[str, str], None]] = None,
    init_script: Optional[str] = None,
    setup_body: Optional[dict] = None,
    salamander: bool = True,
    force: bool = False,
) -> Tuple[bool, str]:
    """
    Создаёт и настраивает Hysteria2-ноду как уже рабочие: общий сертификат,
    Salamander, порт 443, ACL эталона. Online-ноду без force не трогает.
    """
    def _emit(level: str, msg: str) -> None:
        if log_fn:
            log_fn(level, msg)

    def _fail(detail: str, created: bool, node_id: str) -> Tuple[bool, str]:
        _emit("ERROR", detail[:1500])
        _rollback_created_node(api, node_id, created, _emit)
        return False, detail

    ip = (server.ip_address or "").strip()
    if not ip:
        detail = "У сервера не указан IP. Впишите адрес в карточке сервера и запустите инициализацию снова."
        _emit("ERROR", detail)
        return False, detail

    if django_ssh_looks_weak(server):
        detail = (
            "Пароль SSH у этого сервера пустой или стоит заглушка. "
            "Панель заходит на сервер по этому паролю, без него Hysteria не установится. "
            "Впишите настоящий пароль root в карточке сервера и запустите инициализацию снова."
        )
        _emit("ERROR", detail)
        return False, detail

    api = api or CelerityAPI()
    created = False
    node_id = ""

    try:
        group_id = _celerity_group_id(api)
    except RuntimeError as e:
        detail = (
            f"{e} "
            "Проверьте ключ API панели и имя группы серверов в настройках, затем запустите инициализацию снова."
        )
        _emit("ERROR", detail)
        return False, detail

    _emit("INFO", f"Шаг 1. Ищу в панели сервер {ip}.")
    ok_find, found_id = api.find_node_id_by_ip(ip, node_type)
    if ok_find:
        node_id = found_id
        ok_doc, doc, doc_err = _node_ready_snapshot(api, node_id)
        if not ok_doc:
            return _fail(doc_err, False, "")
        if node_is_online(doc) and not force:
            detail = (
                "Нода с этим IP уже есть в панели и online. "
                "Повторно setup не запускаю, obfs, порты и сертификат не меняю."
            )
            _emit("INFO", detail)
            return True, detail

    ok_ref, reference, ref_err = find_reference_hysteria_node(api, ip)
    if not ok_ref:
        _emit("ERROR", ref_err)
        return False, ref_err
    _emit("INFO", "Шаг 2. Беру общий сертификат и ACL с эталонной online-ноды.")
    ok_tls, material, tls_err = fetch_reference_tls(api, reference)
    if not ok_tls:
        _emit("ERROR", tls_err)
        return False, tls_err
    ok_geo, geo_files, geo_err = fetch_reference_geo_files(reference)
    if not ok_geo:
        _emit("ERROR", geo_err)
        return False, geo_err

    obfs_password = ""
    if not ok_find:
        obfs_password = new_salamander_password()
        _emit(
            "INFO",
            "В панели такой ноды нет. Создаю карточку: порт 443, без прыжков портов. "
            "Пароль обфускации в лог не пишу.",
        )
        ok_c, nid, err_c = create_celerity_node_or_find(
            api, server, group_id, node_type, ip, obfs_password=obfs_password
        )
        if not ok_c:
            detail = (
                f"Не удалось создать ноду в панели: {err_c!r}. "
                "Проверьте, что панель отвечает и у API-ключа есть право создавать ноды."
            )
            _emit("ERROR", detail)
            return False, detail
        node_id = nid
        created = True
        _emit("INFO", "Карточка ноды создана.")
    else:
        _emit("INFO", "Нода с этим адресом уже есть и не online. Настраиваю её, новую не создаю.")

    _emit("INFO", "Шаг 3. Включаю Salamander до установки. Уже заданный пароль не меняю.")
    ok_obfs, obfs_detail = save_hysteria_salamander(
        api, node_id, _emit, password=obfs_password
    )
    if not ok_obfs:
        return _fail(obfs_detail, created, node_id)

    ok_place, place_err = _apply_country_and_flag(api, node_id, server, _emit)
    if not ok_place:
        return _fail(place_err, created, node_id)

    ok_acl, acl_err = _apply_reference_acl(api, node_id, reference, _emit)
    if not ok_acl:
        return _fail(acl_err, created, node_id)

    sni = resolve_celerity_node_sni()
    remember_hysteria_sni(server, sni, _emit)
    node_update = {
        "sni": sni,
        "port": 443,
        "portRange": "443",
        "subscriptionVariants": "tls",
        "useTlsFiles": True,
        "domain": "",
    }
    if init_script:
        node_update["initScript"] = init_script
        _emit("INFO", "К установке приложен скрипт файрвола.")
    ok_put, err_put = api.update_node(node_id, node_update)
    if not ok_put:
        return _fail(f"Не удалось записать SNI, порт и useTlsFiles: {err_put!r}", created, node_id)

    _emit("INFO", "Шаг 4. Проверяю, кто слушает TCP и UDP 443.")
    ok_port, port_err = check_port_443(api, node_id)
    if not ok_port:
        return _fail(port_err, created, node_id)

    _emit("INFO", "Шаг 5. Кладу общий сертификат и geosite.dat на ноду до установки и ограничиваю journald.")
    ok_cert, cert_err = install_shared_tls(api, node_id, material)
    if not ok_cert:
        return _fail(cert_err, created, node_id)
    ok_geo_put, geo_put_err = install_geo_files(server, geo_files)
    if not ok_geo_put:
        return _fail(geo_put_err, created, node_id)
    if geo_files.get("geoip"):
        acl = dict(acl_settings_of(reference))
        acl["geosite"] = geo_files["geosite_path"]
        acl["geoip"] = geo_files["geoip_path"]
        ok_geo_acl, geo_acl_err = api.update_node(node_id, {"acl": acl})
        if not ok_geo_acl:
            return _fail(f"Не удалось указать путь geoip.dat: {geo_acl_err!r}", created, node_id)
    _emit("INFO", "На ноду записаны geosite.dat и geoip.dat с эталона.")

    body = dict(setup_body or {})
    body["installHysteria"] = True if setup_body is None else body.get("installHysteria", True)
    body["setupPortHopping"] = False
    body["restartService"] = True if setup_body is None else body.get("restartService", True)
    if setup_body is None:
        body = {
            "installHysteria": True,
            "setupPortHopping": False,
            "restartService": True,
        }
    _emit("INFO", "Шаг 6. Ставлю Hysteria. Прыжки портов выключены, SNI bing.com.")
    ok_setup, data = api.setup_node(node_id, data=body, request_timeout=setup_timeout)
    logs_text = flatten_setup_logs(data)
    marzban_up = "MARZBAN_NODE_UP" in logs_text
    if not ok_setup and not _hysteria_setup_reached(logs_text):
        failed = (
            "Установка Hysteria не завершилась. "
            f"Журнал панели: {str(data)[:800]}"
        )
        if marzban_up:
            failed = "MARZBAN_NODE_UP " + failed
        return _fail(failed, created, node_id)

    # Setup мог перезаписать сертификат. Возвращаем общий и проверяем pin.
    ok_cert, cert_err = install_shared_tls(api, node_id, material)
    if not ok_cert:
        return _fail(cert_err, created, node_id)
    api.setup_node(
        node_id,
        data={"installHysteria": False, "setupPortHopping": False, "restartService": True},
        request_timeout=180,
    )
    ok_pin, pin_or_err = verify_installed_pin(api, node_id, material["cert_path"])
    if not ok_pin:
        return _fail(
            "Нода не отдаёт общий pin сертификата. В выдачу её не включаю.",
            created,
            node_id,
        )
    try:
        save_hysteria_tls_meta_to_server(server, pin=pin_or_err, sni=sni)
    except Exception as exc:
        return _fail(f"Pin совпал, но в карточку сервера не записался: {exc}", created, node_id)

    _emit("INFO", "Шаг 7. Отправляю конфиг и проверяю Salamander.")
    ok_pushed, pushed_detail = confirm_hysteria_salamander_pushed(api, node_id, _emit)
    if not ok_pushed:
        return _fail(pushed_detail, created, node_id)

    ok_doc, doc, doc_err = _node_ready_snapshot(api, node_id)
    if not ok_doc:
        return _fail(doc_err, created, node_id)
    problems = []
    if not node_is_online(doc):
        problems.append("нода не online")
    if str(doc.get("portRange") or "") != "443":
        problems.append("portRange не 443")
    if not _node_obfs_password(doc):
        problems.append("нет obfs salamander")
    if len(acl_rules_of(doc)) != EXPECTED_ACL_RULE_COUNT:
        problems.append("ACL не из 25 правил")
    if str(doc.get("country") or "").upper() != country_iso_for_server(server):
        problems.append("country пустой")
    if str(doc.get("flag") or "") != _flag_emoji_for_server(server):
        problems.append("flag пустой")
    if problems:
        return _fail("Проверка после установки не прошла: " + ", ".join(problems), created, node_id)

    mark_server_c3_activated(server)
    done = (
        "Готово. Нода online, pin совпадает с общим сертификатом, "
        "Salamander включён, portRange 443, ACL и страна записаны."
    )
    _emit("INFO", done)
    detail = ("MARZBAN_NODE_UP " if marzban_up else "") + done
    return True, detail


def run_setup_init_script(
    server: Server,
    init_script: str,
    *,
    api: Optional[CelerityAPI] = None,
    setup_body: Optional[dict] = None,
    setup_timeout: int = 900,
    log_fn: Optional[Callable[[str, str], None]] = None,
) -> Tuple[bool, str, str]:
    """
    Прогнать initScript через SSH панели Celerity, не помечая сервер как Hysteria.

    Returns:
        (setup_ok, detail, node_id). node_id пустой, если нода не создана.
    """
    def _emit(level: str, msg: str) -> None:
        if log_fn:
            log_fn(level, msg)

    ip = (server.ip_address or "").strip()
    if not ip:
        _emit("ERROR", "пустой ip_address")
        return False, "Пустой ip_address", ""
    if django_ssh_looks_weak(server):
        _emit("WARNING", "пустой или заглушечный SSH password")
        return False, "Пустой или заглушечный SSH password", ""

    api = api or CelerityAPI()
    try:
        group_id = _celerity_group_id(api)
    except RuntimeError as exc:
        _emit("ERROR", str(exc))
        return False, str(exc), ""

    ok_find, found = api.find_node_id_by_ip(ip, "hysteria")
    if ok_find:
        node_id = found
        _emit("DEBUG", f"временная нода уже в панели node_id={node_id!r}")
    else:
        _emit("DEBUG", "POST /nodes (временная нода для SSH)")
        ok_c, node_id, err_c = create_celerity_node_or_find(
            api, server, group_id, "hysteria", ip
        )
        if not ok_c:
            _emit("ERROR", f"create_node: {err_c!r}")
            return False, f"create_node: {err_c!r}", ""

    node_update = {"sni": resolve_celerity_node_sni(), "initScript": init_script}
    ok_put, err_put = api.update_node(node_id, node_update)
    if not ok_put:
        _emit("ERROR", f"PUT initScript: {err_put!r}")
        return False, f"PUT initScript: {err_put!r}", node_id

    body = setup_body if setup_body is not None else {
        "installHysteria": False,
        "setupPortHopping": False,
        "restartService": False,
    }
    _emit("DEBUG", f"POST setup node_id={node_id!r} (timeout {setup_timeout}s)")
    ok_setup, data = api.setup_node(node_id, data=body, request_timeout=setup_timeout)
    logs_text = flatten_setup_logs(data)
    if not ok_setup:
        detail = f"setup_node: {data!r}"
        if "MARZBAN_NODE_UP" in logs_text:
            detail = "MARZBAN_NODE_UP " + detail
        _emit("ERROR", detail[:1500])
        return False, detail, node_id

    detail = logs_text or "OK"
    if "MARZBAN_NODE_UP" not in detail and "MARZBAN_NODE_UP" in str(data):
        detail = "MARZBAN_NODE_UP " + detail
    _emit("INFO", "initScript выполнен")
    return True, detail, node_id


MARZBAN_NODE_CHECK_SCRIPT = r"""#!/bin/bash
set +e
running="$(docker inspect -f '{{.State.Running}}' marzban-node 2>/dev/null || echo false)"
if [ "$running" = "true" ]; then
  echo MARZBAN_NODE_UP
  exit 0
fi
echo MARZBAN_NODE_NOT_RUNNING
exit 1
"""


def setup_response_pending(detail: str) -> bool:
    """Ответ setup оборвался или нода ещё занята предыдущей установкой."""
    text = (detail or "").lower()
    return any(
        needle in text
        for needle in (
            "node is busy",
            "timed out",
            "time-out",
            "connection aborted",
            "connection reset",
            "502",
            "503",
            "504",
            "gateway",
        )
    )


def wait_for_marzban_node(
    server: Server,
    *,
    api: CelerityAPI,
    attempts: int = 20,
    pause_seconds: int = 20,
    log_fn: Optional[Callable[[str, str], None]] = None,
) -> Tuple[bool, str, str]:
    """
    Короткий setup только проверяет контейнер.

    Долгий docker pull часто не укладывается в таймаут прокси перед панелью.
    Установка на сервере при этом продолжается, и следующая проверка её видит.
    """
    last_detail = ""
    last_id = ""
    for attempt in range(1, attempts + 1):
        if log_fn:
            log_fn("DEBUG", f"проверка marzban-node, попытка {attempt}")
        _ok, detail, node_id = run_setup_init_script(
            server,
            MARZBAN_NODE_CHECK_SCRIPT,
            api=api,
            setup_body={
                "installHysteria": False,
                "setupPortHopping": False,
                "restartService": False,
            },
            setup_timeout=180,
            log_fn=None,
        )
        last_detail = detail or ""
        if node_id:
            last_id = node_id
        if "MARZBAN_NODE_UP" in last_detail:
            return True, last_detail, last_id
        if not setup_response_pending(last_detail):
            return False, last_detail, last_id
        if attempt < attempts:
            time.sleep(pause_seconds)
    return False, last_detail, last_id

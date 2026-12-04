"""
Выдача Hysteria2 (C³ CELERITY): ротация пользователя в панели и извлечение TLS-URI из подписки.

Политика: перед созданием нового ключа — удаление пользователя в Marzban и в Celerity,
затем POST /users в Celerity (как на сайте для других протоколов).


Подписка Celerity переписывается: pinSHA256 и SNI с /etc/hysteria/cert.pem,
insecure=1 ставится сразу перед pinSHA256 (или в конец query, если pin нет).
"""
from __future__ import annotations

from typing import Any, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from django.conf import settings

from bot.main.CelerityAPI import CelerityAPI
from bot.main.MarzbanAPI import MarzbanAPI
from bot.main.pasarguard_key_issue import try_delete_pasarguard_user
from bot.models import Server


_DEFAULT_HYSTERIA_SNI = "bing.com"

def try_delete_celerity_user(telegram_user_id) -> None:
    """DELETE /users в Celerity; сетевые/прочие ошибки не пробрасываются (как на сайте)."""
    try:
        CelerityAPI().delete_user(str(telegram_user_id))
    except Exception:
        pass


def _celerity_group_id(api: CelerityAPI) -> str:
    gid_env = getattr(settings, "CELERITY_SERVER_GROUP_ID", None)
    if gid_env:
        return str(gid_env).strip()
    name = getattr(settings, "CELERITY_SERVER_GROUP_NAME", None) or "Марвел"
    ok, data = api.list_groups()
    if not ok:
        raise RuntimeError(f"Celerity list_groups: {data!r}")
    ok2, gid = api.find_group_id_by_name(name, groups_response=data)
    if not ok2:
        raise RuntimeError(f"Celerity: группа «{name}» не найдена: {gid!r}")
    return gid


def ensure_hysteria2_insecure(uri: str) -> str:
    """
    Ставит insecure=1 сразу перед pinSHA256.
    Если pinSHA256 нет — в конец query, перед фрагментом #.
    Повторно не добавляет, если insecure=1 уже есть. Остальные параметры не меняет.
    """
    raw = (uri or "").strip()
    if not raw.lower().startswith("hysteria2://"):
        return uri

    hash_idx = raw.find("#")
    if hash_idx == -1:
        before, fragment = raw, ""
    else:
        before, fragment = raw[:hash_idx], raw[hash_idx:]

    q_idx = before.find("?")
    if q_idx == -1:
        return f"{before}?insecure=1{fragment}"

    base, query = before[: q_idx + 1], before[q_idx + 1 :]
    params = query.split("&") if query else []
    for param in params:
        name, _, value = param.partition("=")
        if name == "insecure" and value == "1":
            return raw

    new_params = []
    inserted = False
    for param in params:
        if not inserted and param.split("=", 1)[0] == "pinSHA256":
            new_params.append("insecure=1")
            inserted = True
        new_params.append(param)
    if not inserted:
        new_params.append("insecure=1")
    return f"{base}{'&'.join(new_params)}{fragment}"


def persist_hysteria2_insecure(vpn_key):
    """Дописывает insecure=1 в сохранённый hysteria2-ключ и записывает его обратно."""
    if vpn_key is None:
        return vpn_key
    current = vpn_key.access_url or ""
    if not current.lower().startswith("hysteria2://"):
        return vpn_key
    updated = ensure_hysteria2_insecure(current)
    if updated != current:
        vpn_key.access_url = updated
        vpn_key.save(update_fields=["access_url"])
    return vpn_key


def sanitize_hysteria2_uri_for_happ(
    uri: str,
    *,
    sni: str,
    pin_sha256: str,
) -> str:
    """
    Убирает insecure/allowInsecure из исходной строки, подставляет sni и pinSHA256
    (hex uppercase), затем ставит insecure=1 сразу перед pinSHA256.
    Сохраняет mport, alpn, obfs и прочие параметры Celerity.
    """
    pin = (pin_sha256 or "").replace(":", "").strip().upper()
    sni_val = (sni or "").strip()
    if not pin or not sni_val:
        raise ValueError("sni и pin_sha256 обязательны для sanitize_hysteria2_uri_for_happ")

    parsed = urlparse(uri)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query.pop("insecure", None)
    query.pop("allowInsecure", None)
    query["sni"] = sni_val
    query["pinSHA256"] = pin
    if "alpn" not in query:
        query["alpn"] = "h3"

    return ensure_hysteria2_insecure(urlunparse(parsed._replace(query=urlencode(query))))



def _default_hysteria_sni() -> str:
    """SNI маскировки. Пустая настройка CELERITY_NODE_SNI — bing.com."""
    raw = getattr(settings, "CELERITY_NODE_SNI", None)
    sni = str(raw).strip() if raw else ""
    return sni or _DEFAULT_HYSTERIA_SNI


def _pin_sha256_from_uri(uri: str) -> str:
    query = dict(parse_qsl(urlparse(uri).query, keep_blank_values=True))
    return (query.get("pinSHA256") or "").replace(":", "").strip().upper()


def hysteria2_uri_has_salamander(uri: str) -> bool:
    query = dict(parse_qsl(urlparse(uri).query, keep_blank_values=True))
    obfs = (query.get("obfs") or "").strip().lower()
    password = (query.get("obfs-password") or "").strip()
    return obfs == "salamander" and bool(password)


def pick_hysteria2_tls_uri(subscription_text: str, server_ip: str) -> Optional[str]:
    """
    Из многострочного ответа GET /files/:token?format=uri — строка hysteria2:// для server_ip
    без port hopping (без query-параметра mport=).
    """
    ip = (server_ip or "").strip()
    if not ip:
        return None
    for raw in subscription_text.splitlines():
        line = raw.strip()
        if not line or "hysteria2://" not in line:
            continue
        if ip not in line:
            continue
        if "mport=" in line.lower():
            continue
        return line
    return None



def pick_hysteria2_hopping_uri(subscription_text: str, server_ip: str) -> Optional[str]:
    """
    Ищет строку с hysteria2:// для server_ip, у которой есть параметр mport
    (port hopping), и возвращает эту строку целиком.
    """
    ip = (server_ip or "").strip()
    if not ip:
        return None

    for raw in subscription_text.splitlines():
        line = raw.strip()
        if not line or "hysteria2://" not in line:
            continue
        if ip not in line:
            continue
        if "mport=" not in line.lower():
            continue
        return line

    return None


def _server_for_hysteria_issue(server_ip: str) -> Optional[Server]:
    ip = (server_ip or "").strip()
    if not ip:
        return None
    return (
        Server.objects.filter(
            ip_address=ip,
            is_c3celeryty_activated=True,
        )
        .order_by("pk")
        .first()
    )



def issue_hysteria2_tls_for_user(
    *,
    telegram_user_id: int,
    display_username: str,
    server_ip: str,
) -> Tuple[bool, Any]:
    """
    Удаляет пользователя в Marzban и Celerity, создаёт в Celerity, отдаёт ссылку
    с pinSHA256/SNI и insecure=1 перед pinSHA256.

    Пустой pin в карточке сервера не мешает выдаче, если pinSHA256 уже есть
    в ссылке панели. Пустой SNI заменяется на bing.com.

    Returns:
        (True, uri: str) или (False, сообщение_об_ошибке)
    """
    uid = str(int(telegram_user_id))
    api = CelerityAPI()
    if getattr(settings, "VPN_MARZBAN_ENABLED", True):
        try:
            MarzbanAPI().delete_user(uid)
        except Exception:
            pass
    try_delete_pasarguard_user(telegram_user_id)
    ok_del, _ = api.delete_user(uid)
    if not ok_del:
        pass

    try:
        gid = _celerity_group_id(api)
    except RuntimeError as e:
        return False, str(e)

    body = {
        "userId": uid,
        "username": (display_username or uid).strip(),
        "enabled": True,
        "groups": [gid],
    }
    ok_c, res_c = api.create_user(body)
    if not ok_c:
        ok_existing, data_g = api.get_user(uid)
        if not ok_existing or not isinstance(data_g, dict):
            return False, f"Celerity create_user: {res_c!r}"
    else:
        ok_g, data_g = api.get_user(uid)
        if not ok_g or not isinstance(data_g, dict):
            return False, f"Celerity get_user: {data_g!r}"

    tok = data_g.get("subscriptionToken")
    if not tok:
        return False, "В ответе get_user нет subscriptionToken"

    ok_s, sub = api.get_subscription_content(str(tok), params={"format": "uri"})
    if not ok_s:
        return False, f"Celerity subscription: {sub!r}"
    if not isinstance(sub, str) or not sub.strip():
        return False, "Пустой ответ подписки (?format=uri)"

    uri = pick_hysteria2_tls_uri(sub, server_ip)
    if not uri:
        uri = pick_hysteria2_hopping_uri(sub, server_ip)
    if not uri:
        return False, (
            f"Не найдена строка hysteria2:// для IP {server_ip!r} в подписке. "
        )

    server = _server_for_hysteria_issue(server_ip)
    if not server:
        return False, f"Нода {server_ip}: сервер Celerity не найден."

    server_pin = (server.hysteria_pin_sha256 or "").replace(":", "").strip().upper()
    pin = server_pin or _pin_sha256_from_uri(uri)
    if not pin:
        return False, (
            f"Нода {server_ip}: нет pinSHA256 ни в карточке сервера, ни в ссылке панели."
        )
    sni = (server.hysteria_tls_sni or "").strip() or _default_hysteria_sni()

    try:
        uri = sanitize_hysteria2_uri_for_happ(
            uri,
            sni=sni,
            pin_sha256=pin,
        )
    except ValueError as e:
        return False, str(e)

    if (server.node_role or "") == Server.NODE_ROLE_HYSTERIA2 and not hysteria2_uri_has_salamander(uri):
        return False, f"Нода {server_ip}: в ссылке нет obfs salamander"

    return True, uri

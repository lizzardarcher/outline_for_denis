"""Выдача VPN-подписки: Marzban (SS+VLESS) или Celerity (Hysteria2)."""
from __future__ import annotations

from datetime import datetime, time, timezone as dt_timezone
from typing import Optional, Tuple
from urllib.parse import quote, urlparse, urlunparse

from django.conf import settings
from django.utils import timezone

from apps.admindashboardx.panel_health import exclude_panel_down_servers
from bot.main.CelerityAPI import CelerityAPI
from bot.main.MarzbanAPI import MarzbanAPI
from bot.main.celerity_key_issue import _celerity_group_id
from bot.models import Logging, Server, TelegramUser, VpnKey, VpnSubscription

PROTOCOL_SS_VLESS = VpnSubscription.PROTOCOL_SS_VLESS
PROTOCOL_HYSTERIA2 = VpnSubscription.PROTOCOL_HYSTERIA2

PROTOCOL_GROUP_LABELS = {
    PROTOCOL_SS_VLESS: "SS / VLESS",
    PROTOCOL_HYSTERIA2: "Hysteria2",
}


def protocol_group_label(protocol_group: str) -> str:
    key = (protocol_group or "").strip().lower()
    return PROTOCOL_GROUP_LABELS.get(key, key or "—")


def _marzban_enabled() -> bool:
    return bool(getattr(settings, "VPN_MARZBAN_ENABLED", True))


def _subscription_host(setting_name: str, default: str) -> str:
    raw = str(getattr(settings, setting_name, None) or default).strip()
    raw = raw.replace("https://", "").replace("http://", "").strip("/")
    return raw or default


def marzban_subscription_host() -> str:
    return _subscription_host("MARZBAN_SUBSCRIPTION_HOST", "2010cloud.com")


def celerity_subscription_host() -> str:
    return _subscription_host("CELERITY_SUBSCRIPTION_HOST", "0810cloud.com")


def rewrite_subscription_host(url: str, host: str) -> str:
    """Оставляет путь и query, подменяет схему и хост на домен-заглушку."""
    raw = (url or "").strip()
    host = (host or "").strip()
    if not raw or not host:
        return ""
    if raw.startswith("/"):
        return f"https://{host}{raw}"
    parsed = urlparse(raw)
    if not parsed.scheme:
        path = raw if raw.startswith("/") else f"/{raw}"
        return f"https://{host}{path}"
    return urlunparse(parsed._replace(scheme="https", netloc=host))


def build_marzban_subscription_url(user_payload: dict) -> str:
    host = marzban_subscription_host()
    raw = ""
    if isinstance(user_payload, dict):
        raw = str(user_payload.get("subscription_url") or "").strip()
        if not raw:
            token = str(
                user_payload.get("subscription_token")
                or user_payload.get("token")
                or ""
            ).strip()
            if token:
                raw = f"/sub/{token}"
    return rewrite_subscription_host(raw, host)


def build_celerity_subscription_url(token: str) -> str:
    tok = quote(str(token or "").strip(), safe="")
    if not tok:
        return ""
    prefix = str(
        getattr(settings, "CELERITY_SUBSCRIPTION_PATH_PREFIX", None) or "/api/files"
    ).strip()
    if not prefix.startswith("/"):
        prefix = f"/{prefix}"
    prefix = prefix.rstrip("/")
    return f"https://{celerity_subscription_host()}{prefix}/{tok}"


def subscription_expire_datetime(user: TelegramUser) -> Optional[datetime]:
    """Конец оплаченной даты: доступ действует до 23:59:59 UTC этого дня."""
    exp = getattr(user, "subscription_expiration", None)
    if not exp:
        return None
    return datetime.combine(exp, time(23, 59, 59), tzinfo=dt_timezone.utc)


def marzban_expire_timestamp(user: TelegramUser) -> int:
    expire_at = subscription_expire_datetime(user)
    if expire_at is None:
        return 0
    return int(expire_at.timestamp())


def celerity_expire_at(user: TelegramUser) -> Optional[str]:
    expire_at = subscription_expire_datetime(user)
    if expire_at is None:
        return None
    return expire_at.strftime("%Y-%m-%dT%H:%M:%SZ")


def _eligible_servers(**filters):
    return exclude_panel_down_servers(Server.objects.filter(is_active=True, **filters))


def has_marzban_nodes() -> bool:
    return _eligible_servers(is_activated_vless=True).exists()


def has_celerity_nodes() -> bool:
    return _eligible_servers(is_c3celeryty_activated=True).exists()


def _upsert_subscription(
    *,
    user: TelegramUser,
    panel: str,
    protocol_group: str,
    subscription_url: str,
) -> VpnSubscription:
    sub, _ = VpnSubscription.objects.update_or_create(
        user=user,
        protocol_group=protocol_group,
        defaults={
            "panel": panel,
            "subscription_url": subscription_url,
        },
    )
    VpnKey.objects.filter(user=user).delete()
    return sub


def _log_panel_error(user: TelegramUser, message: str) -> None:
    Logging.objects.create(
        category="vpn",
        log_level="WARNING",
        message=message[:4000],
        datetime=timezone.now(),
        user=user,
    )


def _marzban_user_payload(user: TelegramUser) -> dict:
    uid = str(user.user_id)
    expire = marzban_expire_timestamp(user)
    api = MarzbanAPI()
    ok, payload = api.get_user(username=uid)
    if ok and isinstance(payload, dict):
        if payload.get("expire") != expire:
            api.modify_user(uid, expire=expire)
            get_ok, refreshed = api.get_user(username=uid)
            if get_ok and isinstance(refreshed, dict):
                return refreshed
        return payload

    create_ok, create_result = api.create_user(username=uid, protocol=None, expire=expire)
    if not create_ok:
        if isinstance(create_result, dict) and create_result.get("status_code") == 409:
            get_ok, get_result = api.get_user(username=uid)
            if get_ok and isinstance(get_result, dict):
                api.modify_user(uid, expire=expire)
                return get_result
        raise ValueError(f"Marzban create_user failed: {create_result}")
    get_ok, get_result = api.get_user(username=uid)
    if not get_ok or not isinstance(get_result, dict):
        raise ValueError(f"Marzban get_user failed: {get_result}")
    return get_result


def _celerity_user_payload(user: TelegramUser) -> dict:
    uid = str(user.user_id)
    expire_at = celerity_expire_at(user)
    api = CelerityAPI()
    ok, data = api.get_user(uid)
    if ok and isinstance(data, dict) and data.get("subscriptionToken"):
        if expire_at and data.get("expireAt") != expire_at:
            api.update_user(uid, {"expireAt": expire_at})
            get_ok, refreshed = api.get_user(uid)
            if get_ok and isinstance(refreshed, dict):
                return refreshed
        return data

    try:
        gid = _celerity_group_id(api)
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc

    body = {
        "userId": uid,
        "username": (user.username or uid).strip(),
        "enabled": True,
        "groups": [gid],
    }
    if expire_at:
        body["expireAt"] = expire_at
    ok_c, res_c = api.create_user(body)
    ok_g, data_g = api.get_user(uid)
    if (not ok_g or not isinstance(data_g, dict)) and ok_c and isinstance(res_c, dict):
        data_g = res_c
        ok_g = True
    if not ok_g or not isinstance(data_g, dict):
        raise ValueError(f"Celerity create_user failed: {res_c!r}")
    return data_g


def _issue_marzban_subscription(user: TelegramUser) -> Tuple[bool, str, Optional[str]]:
    if not _marzban_enabled():
        return False, "Ошибка создания подписки: Marzban сейчас недоступен.", None
    if not has_marzban_nodes():
        return False, "Ошибка создания подписки! Нет доступных серверов SS / VLESS.", None

    try:
        payload = _marzban_user_payload(user)
    except ValueError as exc:
        return False, f"Ошибка создания подписки: {exc}", None

    subscription_url = build_marzban_subscription_url(payload)
    if not subscription_url:
        return False, "Ошибка создания подписки: Marzban не вернул ссылку.", None

    _upsert_subscription(
        user=user,
        panel=VpnSubscription.PANEL_MARZBAN,
        protocol_group=PROTOCOL_SS_VLESS,
        subscription_url=subscription_url,
    )
    return True, "Подписка SS / VLESS создана.", subscription_url


def _issue_celerity_subscription(user: TelegramUser) -> Tuple[bool, str, Optional[str]]:
    if not has_celerity_nodes():
        return False, "Ошибка создания подписки! Нет доступных серверов Hysteria2.", None

    try:
        data_g = _celerity_user_payload(user)
    except ValueError as exc:
        return False, f"Ошибка создания подписки Hysteria2: {exc}", None

    token = data_g.get("subscriptionToken")
    if not token:
        return False, "Ошибка создания подписки Hysteria2: нет subscriptionToken.", None

    subscription_url = build_celerity_subscription_url(str(token))
    if not subscription_url:
        return False, "Ошибка создания подписки Hysteria2: пустая ссылка.", None

    _upsert_subscription(
        user=user,
        panel=VpnSubscription.PANEL_CELERITY,
        protocol_group=PROTOCOL_HYSTERIA2,
        subscription_url=subscription_url,
    )
    return True, "Подписка Hysteria2 создана.", subscription_url


def issue_vpn_subscription_for_user(
    user: TelegramUser,
    protocol_group: str,
) -> Tuple[bool, str, Optional[str]]:
    """
    Создаёт VPN-подписку нужного типа или возвращает уже выданную ссылку.

    Повторный запрос того же типа не удаляет и не пересоздаёт пользователя панели.
    Выдача одного типа не трогает пользователя второй панели.

    Caller must hold ``acquire_vpn_key_create_lock(user.user_id)``.

    Returns:
        (success, user_message, subscription_url or None)
    """
    if not user.subscription_status:
        return False, "Ошибка создания подписки! Нет активной оплаты.", None

    protocol_group = (protocol_group or "").strip().lower()
    if protocol_group in ("outline", "vless", "ss", "ss/vless"):
        protocol_group = PROTOCOL_SS_VLESS

    if protocol_group == PROTOCOL_SS_VLESS:
        return _issue_marzban_subscription(user)
    if protocol_group == PROTOCOL_HYSTERIA2:
        return _issue_celerity_subscription(user)
    return False, "Ошибка создания подписки! Неизвестный тип.", None


def sync_vpn_subscription_expire(user: TelegramUser) -> None:
    """Обновляет срок уже созданных панельных пользователей. Ссылки не меняет."""
    if not user or not user.subscription_status or not user.subscription_expiration:
        return
    if not VpnSubscription.objects.filter(user=user).exists():
        return

    uid = str(user.user_id)
    expire = marzban_expire_timestamp(user)
    expire_at = celerity_expire_at(user)
    panels = set(
        VpnSubscription.objects.filter(user=user).values_list("panel", flat=True)
    )

    if VpnSubscription.PANEL_MARZBAN in panels and _marzban_enabled():
        try:
            api = MarzbanAPI()
            ok, payload = api.get_user(username=uid)
            if ok and isinstance(payload, dict):
                mod_ok, mod_result = api.modify_user(uid, expire=expire)
                if not mod_ok:
                    _log_panel_error(user, f"[SUB] [Marzban expire] {mod_result}")
        except Exception as exc:
            _log_panel_error(user, f"[SUB] [Marzban expire] {exc}")

    if VpnSubscription.PANEL_CELERITY in panels:
        try:
            api = CelerityAPI()
            ok, payload = api.get_user(uid)
            if ok and isinstance(payload, dict) and expire_at:
                mod_ok, mod_result = api.update_user(uid, {"expireAt": expire_at})
                if not mod_ok:
                    _log_panel_error(user, f"[SUB] [Celerity expire] {mod_result}")
        except Exception as exc:
            _log_panel_error(user, f"[SUB] [Celerity expire] {exc}")


def logging_context_for_subscription(protocol_group: str) -> str:
    return f"[{protocol_group_label(protocol_group)}]"

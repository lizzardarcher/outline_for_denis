
"""Ссылки подписки пользователя megafoll для тестового бота."""
from __future__ import annotations

from typing import Optional, Tuple, Union

from django.conf import settings

from bot.main.CelerityAPI import CelerityAPI
from bot.main.MarzbanAPI import MarzbanAPI
from bot.main.celerity_key_issue import _celerity_group_id
from bot.main.vpn_subscription_issue import (
    PROTOCOL_HYSTERIA2,
    PROTOCOL_SS_VLESS,
    build_celerity_subscription_url,
    build_marzban_subscription_url,
    protocol_group_label,
)
from bot.models import TelegramUser


def source_username() -> str:
    raw = getattr(settings, "SUB_TEST_BOT_SOURCE_USERNAME", None) or "megafoll"
    return str(raw).strip().lstrip("@") or "megafoll"


def source_user() -> Optional[TelegramUser]:
    return TelegramUser.objects.filter(username__iexact=source_username()).first()


def _marzban_payload(uid: str) -> Tuple[bool, Union[dict, str]]:
    api = MarzbanAPI()
    ok, payload = api.get_user(uid)
    if ok and isinstance(payload, dict):
        return True, payload

    create_ok, create_result = api.create_user(username=uid, protocol=None)
    if not create_ok:
        if isinstance(create_result, dict) and create_result.get("status_code") == 409:
            get_ok, get_result = api.get_user(uid)
            if get_ok and isinstance(get_result, dict):
                return True, get_result
        return False, f"Marzban: {create_result}"

    get_ok, get_result = api.get_user(uid)
    if not get_ok or not isinstance(get_result, dict):
        return False, f"Marzban: {get_result}"
    return True, get_result


def _celerity_token(uid: str, username: str) -> Tuple[bool, str]:
    api = CelerityAPI()
    ok, data = api.get_user(uid)
    if not ok or not isinstance(data, dict) or not data.get("subscriptionToken"):
        try:
            gid = _celerity_group_id(api)
        except RuntimeError as exc:
            return False, str(exc)
        body = {
            "userId": uid,
            "username": (username or uid).strip(),
            "enabled": True,
            "groups": [gid],
        }
        created, created_data = api.create_user(body)
        ok, data = api.get_user(uid)
        if (not ok or not isinstance(data, dict)) and created and isinstance(created_data, dict):
            data = created_data
            ok = True
        if not ok or not isinstance(data, dict):
            return False, f"Celerity: {created_data if not created else data}"

    token = str(data.get("subscriptionToken") or "").strip()
    if not token:
        return False, "Celerity: нет subscriptionToken."
    return True, token


def resolve_subscription_link(protocol_group: str) -> Tuple[bool, str, Optional[str]]:
    """
    Возвращает ссылку подписки аккаунта megafoll.

    Панельного пользователя создаёт только если его ещё нет.
    Записи VpnKey и VpnSubscription не меняет.
    """
    user = source_user()
    if user is None:
        return False, f"В базе нет Telegram-пользователя {source_username()}.", None

    uid = str(user.user_id)
    protocol_group = (protocol_group or "").strip().lower()
    if protocol_group in ("outline", "vless", "ss", "ss/vless", "ss_vless"):
        protocol_group = PROTOCOL_SS_VLESS

    if protocol_group == PROTOCOL_SS_VLESS:
        ok, payload = _marzban_payload(uid)
        if not ok:
            return False, str(payload), None
        url = build_marzban_subscription_url(payload)
        if not url:
            return False, "Marzban не вернул ссылку подписки.", None
        return True, protocol_group_label(protocol_group), url

    if protocol_group == PROTOCOL_HYSTERIA2:
        ok, token_or_error = _celerity_token(uid, user.username or uid)
        if not ok:
            return False, token_or_error, None
        url = build_celerity_subscription_url(token_or_error)
        if not url:
            return False, "Celerity не вернул ссылку подписки.", None
        return True, protocol_group_label(protocol_group), url

    return False, "Неизвестный тип подписки.", None

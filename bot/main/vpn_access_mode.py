
"""Режим выдачи VPN-доступа: ключ или ссылка подписки."""
from django.conf import settings


def subscription_link_enabled() -> bool:
    return bool(getattr(settings, "SUBSCRIPTION_LINK", False))

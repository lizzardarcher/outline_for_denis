"""Простой Telegram-бот: выдаёт тестовые ссылки подписки аккаунта megafoll."""
from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import django_orm  # noqa: E402
from django.conf import settings  # noqa: E402
from telebot import TeleBot  # noqa: E402
from telebot.types import InlineKeyboardButton, InlineKeyboardMarkup  # noqa: E402

from bot.main.sub_test_links import (  # noqa: E402
    resolve_subscription_link,
    source_username,
)
from bot.main.vpn_subscription_issue import PROTOCOL_HYSTERIA2, PROTOCOL_SS_VLESS  # noqa: E402


def _token() -> str:
    token = str(getattr(settings, "SUB_TEST_BOT_TOKEN", "") or "").strip()
    if not token:
        raise SystemExit("В .env не задан SUB_TEST_BOT_TOKEN.")
    return token


def _menu() -> InlineKeyboardMarkup:
    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton("SS / VLESS", callback_data="sub:ss_vless"))
    markup.add(InlineKeyboardButton("Hysteria2", callback_data="sub:hysteria2"))
    return markup


bot = TeleBot(_token(), parse_mode="HTML")


@bot.message_handler(commands=["start", "menu"])
def start(message):
    bot.send_message(
        message.chat.id,
        (
            f"Тестовые ссылки подписки аккаунта <b>{source_username()}</b>.\n"
            "Выберите тип подключения."
        ),
        reply_markup=_menu(),
    )


@bot.callback_query_handler(func=lambda call: str(call.data or "").startswith("sub:"))
def send_link(call):
    protocol_group = str(call.data).split(":", 1)[-1]
    if protocol_group not in (PROTOCOL_SS_VLESS, PROTOCOL_HYSTERIA2):
        bot.answer_callback_query(call.id, "Неизвестный тип.")
        return

    bot.answer_callback_query(call.id, "Получаю ссылку...")
    ok, label_or_error, url = resolve_subscription_link(protocol_group)
    if not ok or not url:
        bot.send_message(call.message.chat.id, label_or_error, reply_markup=_menu())
        return

    bot.send_message(
        call.message.chat.id,
        f"{label_or_error}\n<code>{url}</code>",
        reply_markup=_menu(),
    )


if __name__ == "__main__":
    bot.infinity_polling(timeout=30, long_polling_timeout=30, skip_pending=True)

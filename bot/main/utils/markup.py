from django.conf import settings
from telebot.types import InlineKeyboardMarkup
from telebot.types import InlineKeyboardButton
from telebot.types import LabeledPrice
from telebot.types import ShippingOption

import django_orm
from bot.models import Prices, Country, TelegramUser, Server

from apps.payment.cryptocloud_common import is_cryptocloud_allowed_for_user

from bot.main.server_protocol import countries_for_protocol
from bot.main.vpn_access_mode import subscription_link_enabled


btn_back = InlineKeyboardButton(text=f'🔙 Назад', callback_data=f'back')
DOMAIN = settings.DOMAIN
ALIAS_DOMAIN = settings.ALIAS_DOMAIN

def get_app_or_start():
    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton(text=f'📲 Скачать приложение', callback_data=f'download_app'))
    markup.add(InlineKeyboardButton(text=f'Приложение установлено 👌', callback_data=f'app_installed'))
    markup.add(btn_back)
    return markup


def start(user: TelegramUser = None):
    markup = InlineKeyboardMarkup()
    btn1 = InlineKeyboardButton(text=f'💡 Управление VPN', callback_data=f'manage')
    btn2 = InlineKeyboardButton(text=f'👨 Профиль', callback_data=f'profile')
    btn3 = InlineKeyboardButton(text=f'🆘 Помощь', callback_data=f'help')
    btn4 = InlineKeyboardButton(text=f'ℹ Информация', callback_data=f'common_info')
    btn5 = InlineKeyboardButton(text=f'✅ Попробовать 3 дня за ({Prices.objects.get(pk=1).price_5} р)',
                                callback_data=f'account:sub:3_days_trial')
    btn6 = InlineKeyboardButton(text=f'💲 Приобрести подписку', callback_data=f'account:choose_payment')
    btn7 = InlineKeyboardButton(text=f'📲 Скачать приложение', callback_data=f'download_app')
    markup.row(btn1, btn2)
    markup.row(btn4, btn3)
    markup.row(btn5)
    markup.row(btn6)
    markup.row(btn7)
    # if user and (user.username or "").strip().lower() == "megafoll":
    #     markup.row(InlineKeyboardButton(text='🛰 TG Proxy', callback_data='tgproxy:show'))
    return markup



def choose_protocol(user: TelegramUser = None):
    markup = InlineKeyboardMarkup()
    if subscription_link_enabled():
        markup.add(InlineKeyboardButton(text="SS / VLESS", callback_data="protocol_ss_vless"))
        markup.add(InlineKeyboardButton(text="⚡ Hysteria2", callback_data="protocol_hysteria2"))
    else:
        markup.add(InlineKeyboardButton(text="⚡ Hysteria2", callback_data="protocol_hysteria2"))
        markup.add(InlineKeyboardButton(text=f'🚀 VLESS', callback_data=f'protocol_vless'))
        markup.add(InlineKeyboardButton(text=f'🔑 OUTLINE', callback_data=f'protocol_outline'))
    markup.add(btn_back)
    return markup



HAPP_IOS_URL = 'https://apps.apple.com/us/app/happ-proxy-utility/id6504287215'
HIDDIFY_ANDROID_PLAY_URL = 'https://play.google.com/store/apps/details?id=app.hiddify.com'
HIDDIFY_WINDOWS_URL = 'https://github.com/hiddify/hiddify-app/releases/latest/download/Hiddify-Windows-Setup-x64.exe'
HIDDIFY_LINUX_URL = 'https://github.com/hiddify/hiddify-app/releases/latest/download/Hiddify-Linux-x64.AppImage'
V2RAYNG_ANDROID_URL = 'https://github.com/2dust/v2rayNG/releases/latest'
V2RAYTUN_ANDROID_APK_URL = 'https://v2raytun.lxst-code.workers.dev/android'
V2BOX_ANDROID_URL = 'https://play.google.com/store/apps/details?id=dev.hexasoftware.v2box'


def download_app():
    markup = InlineKeyboardMarkup()
    if subscription_link_enabled():
        markup.add(InlineKeyboardButton(
            text='📱 iPhone/iPad (Happ)',
            url=HAPP_IOS_URL,
        ))
        markup.add(InlineKeyboardButton(
            text='📱 Android (Hiddify)',
            url=HIDDIFY_ANDROID_PLAY_URL,
        ))
        markup.add(InlineKeyboardButton(
            text='📱 Android (v2rayNG)',
            url=V2RAYNG_ANDROID_URL,
        ))
        markup.add(InlineKeyboardButton(
            text='📺 Android TV (v2RayTun)',
            url=V2RAYTUN_ANDROID_APK_URL,
        ))
        markup.add(InlineKeyboardButton(
            text='💻 Windows (Hiddify)',
            url=HIDDIFY_WINDOWS_URL,
        ))
        markup.add(InlineKeyboardButton(
            text='💻 macOS (Happ)',
            url=HAPP_IOS_URL,
        ))
        markup.add(InlineKeyboardButton(
            text='💻 Linux (Hiddify)',
            url=HIDDIFY_LINUX_URL,
        ))
    else:
        markup.add(InlineKeyboardButton(text=f'📱 iPhone/iPad (Outline)',
                                        url=f'https://itunes.apple.com/app/outline-app/id1356177741'))
        markup.add(InlineKeyboardButton(text=f'📱 Android (Outline)',
                                        url=f'https://play.google.com/store/apps/details?id=org.outline.android.client'))
        markup.add(InlineKeyboardButton(text=f'📺 Android TV (Outline)',
                                        url=f'https://github.com/agolyud/VPN_Outline_TV/releases/'))
        markup.add(InlineKeyboardButton(text=f'💻 Windows (Outline)',
                                        url=f'https://github.com/Jigsaw-Code/outline-apps/releases/download/v1.10.1/Outline-Client.exe'))
        markup.add(InlineKeyboardButton(text=f'💻 MacOS (Outline)',
                                        url=f'https://apps.apple.com/ru/app/outline-secure-internet-access/id1356178125'))
        markup.add(InlineKeyboardButton(text=f'💻 Linux (Outline)',
                                        url=f'https://s3.amazonaws.com/outline-releases/client/linux/stable/Outline-Client.AppImage'))
        markup.add(InlineKeyboardButton(text=f'📱 iPhone/iPad (Vless)',
                                        url=HAPP_IOS_URL))
        markup.add(InlineKeyboardButton(text=f'📱 Android (Vless)',
                                        url=V2BOX_ANDROID_URL))
        markup.add(InlineKeyboardButton(text=f'📺 Android TV (Vless)',
                                        url=V2RAYTUN_ANDROID_APK_URL))
        markup.add(InlineKeyboardButton(text=f'💻 Windows (Vless)',
                                        url=f'https://github.com/InvisibleManVPN/InvisibleMan-XRayClient/releases'))
        markup.add(InlineKeyboardButton(text=f'💻 MacOS (Vless)',
                                        url=f'https://disk.yandex.ru/d/lbLtZZ_7KMsbmw'))
        markup.add(InlineKeyboardButton(text=f'💻 Linux (Vless)', url=f'https://snapcraft.io/v4freedom'))
    markup.add(InlineKeyboardButton(text='📋 Все приложения', url=f'{ALIAS_DOMAIN}/app_links/'))
    markup.add(InlineKeyboardButton(text=f'Приложение установлено 👌', callback_data=f'app_installed'))
    markup.add(btn_back)
    return markup


def help_markup():
    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton(text='Ссылки на скачивание', url=f'{ALIAS_DOMAIN}/app_links/'))
    markup.add(InlineKeyboardButton(text='Документы сервиса', url=f'{ALIAS_DOMAIN}/documents/'))
    markup.add(InlineKeyboardButton(text='Инструкция', url=f'{ALIAS_DOMAIN}/instruction/'))
    markup.add(InlineKeyboardButton(text='Договор оферты', url=f'{ALIAS_DOMAIN}/oferta/'))
    markup.add(InlineKeyboardButton(text='Политика конфиденциальности', url=f'{ALIAS_DOMAIN}/policy/'))
    markup.add(btn_back)
    return markup


def back():
    markup = InlineKeyboardMarkup()
    markup.add(btn_back)
    return markup


def for_sender():
    markup = InlineKeyboardMarkup()
    btn1 = InlineKeyboardButton(text=f'💡 Управление VPN', callback_data=f'manage')
    markup.add(btn1)
    return markup


def get_avail_location(protocol: str):
    markup = InlineKeyboardMarkup()
    for country in countries_for_protocol(protocol):
        if not (country.name or "").strip():
            continue
        markup.add(InlineKeyboardButton(
            text=country.name_for_app,
            callback_data=f'country:{protocol}:{country.name}',
        ))
    markup.add(btn_back)
    return markup


def get_subscription():
    markup = InlineKeyboardMarkup()
    btn2 = InlineKeyboardButton(text=f'💲 Приобрести подписку', callback_data=f'account:choose_payment')
    btn3 = InlineKeyboardButton(text=f'🆘 Помощь', callback_data=f'popup_help')
    markup.row(btn2)
    markup.row(btn3)
    markup.row(btn_back)
    return markup


def cancel_subscription(special_price=None):
    markup = InlineKeyboardMarkup()
    if special_price:
        markup.row(InlineKeyboardButton(
            text=f'🎁 Продлить со скидкой за {special_price}₽',
            callback_data='account:month_spec',
        ))
    markup.row(InlineKeyboardButton(text='🛑 Отменить', callback_data='account:cancelled_sbs'))
    markup.row(btn_back)
    return markup



def proceed_to_profile():
    markup = InlineKeyboardMarkup()
    btn1 = InlineKeyboardButton(text=f'👨 Профиль', callback_data=f'profile')
    markup.row(btn1)
    markup.row(btn_back)
    return markup


def my_profile(user: TelegramUser):
    markup = InlineKeyboardMarkup()
    btn2 = InlineKeyboardButton(text=f'💲 Купить подписку', callback_data=f'account:choose_payment')
    btn3 = InlineKeyboardButton(text=f'🤝 Реферальная программа', callback_data=f'referral')
    btn4 = InlineKeyboardButton(text=f'🛑 Отменить подписку', callback_data=f'account:cancel_subscription')
    btn5 = InlineKeyboardButton(text=f'🔐 Доступ к сайту', callback_data='account:site_access')
    btn6 = InlineKeyboardButton(text=f'♻️ Изменить пароль на сайте', callback_data='account:site_change_password')
    btn7 = InlineKeyboardButton(text=f'Договор оферты', url=f'{DOMAIN}/oferta/')
    markup.row(btn2)
    markup.row(btn3)
    markup.row(btn4)
    markup.row(btn5)
    markup.row(btn6)
    markup.row(btn7)
    markup.row(btn_back)
    return markup


def payment_menu(payment_type: str, user):
    markup = InlineKeyboardMarkup()



    markup.add(
        InlineKeyboardButton(
            text='CloudPayments (СБП, Банковская карта)',
            callback_data=f'account:payment:cloudpayments:{payment_type}'
        )
    )

    markup.add(
        InlineKeyboardButton(
            text='Юкасса (СБП, Банковская карта)',
            callback_data=f'account:payment:ukassa:{payment_type}'
        )
    )
    # if is_cryptocloud_allowed_for_user(user):
    #     markup.add(
    #         InlineKeyboardButton(
    #             text='CryptoCloud (криптовалюта)',
    #             callback_data=f'account:payment:cryptocloud:{payment_type}'
    #         )
    #     )
    # Для тестирования
    # if user.user_id == 5566146968 or user.user_id == 443210329:
    # markup.add(
    #     InlineKeyboardButton(
    #         text='Робокасса (Банковская карта)',
    #         callback_data=f'account:payment:robokassa:{payment_type}'
    #     )
    # )

    # markup.add(
    #     InlineKeyboardButton(
    #         text='Криптовалюта (USDT, TON)',
    #         callback_data=f'account:payment:cryptobot:{payment_type}'
    #     )
    # )
    markup.add(
        InlineKeyboardButton(
            text='Документы сервиса',
            url=f'{ALIAS_DOMAIN}/documents/'
        )
    )
    markup.add(btn_back)
    return markup


def choose_subscription():
    markup = InlineKeyboardMarkup()
    price = Prices.objects.get(pk=1)
    markup.add(InlineKeyboardButton(text=f'🟢 3 дня ({price.price_5} р)', callback_data=f'account:sub:3_days_trial'))
    markup.add(InlineKeyboardButton(text=f'🟢 1 месяц ({price.price_1} р)', callback_data=f'account:sub:1'))
    markup.add(InlineKeyboardButton(text=f'🟢 3 месяца ({price.price_2} р)', callback_data=f'account:sub:2'))
    markup.add(InlineKeyboardButton(text=f'🟢 6 месяцев ({price.price_3} р)', callback_data=f'account:sub:3'))
    markup.add(InlineKeyboardButton(text=f'🟢 1 год ({price.price_4} р)', callback_data=f'account:sub:4'))

    markup.add(btn_back)
    return markup


def choose_special_price():
    markup = InlineKeyboardMarkup()
    price = Prices.objects.get(pk=1)
    markup.add(InlineKeyboardButton(text=f'🟢 1 месяц ({price.price_special} р)', callback_data=f'account:sub:special'))
    markup.add(btn_back)
    return markup


def key_menu(country: str = "", protocol: str = ""):
    markup = InlineKeyboardMarkup()
    if subscription_link_enabled():
        protocol = protocol or "ss_vless"
        btn1 = InlineKeyboardButton(text='🔃 Обновить подписку', callback_data=f'account:{protocol}:swap_confirm')
    else:
        btn1 = InlineKeyboardButton(text=f'🔃 Заменить ключ', callback_data=f'account:{protocol}:swap_confirm_{country}')
    btn2 = InlineKeyboardButton(text=f'❔ Помощь', callback_data=f'help')
    markup.row(btn1, btn2)
    markup.row(btn_back)
    return markup


def swap_key_confirm(country: str = "", protocol: str = ""):
    markup = InlineKeyboardMarkup()
    if subscription_link_enabled():
        protocol = protocol or "ss_vless"
        markup.add(
            InlineKeyboardButton(
                text='✅ Да, обновить',
                callback_data=f'account:{protocol}:swap_sub',
            )
        )
        markup.add(
            InlineKeyboardButton(
                text='❌ Отмена',
                callback_data=f'protocol_{protocol}',
            )
        )
    else:
        markup.add(
            InlineKeyboardButton(
                text='✅ Да, заменить',
                callback_data=f'account:{protocol}:swap_key_{country}',
            )
        )
        markup.add(
            InlineKeyboardButton(
                text='❌ Отмена',
                callback_data=f'country:{protocol}:{country}',
            )
        )
    markup.row(btn_back)
    return markup


def credentials_back():
    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton(text='👨 Профиль', callback_data='profile'))
    return markup


def get_new_key(country: str = "", protocol: str = ""):
    markup = InlineKeyboardMarkup()
    if subscription_link_enabled():
        protocol = protocol or "ss_vless"
        btn1 = InlineKeyboardButton(text='🔑 Получить подписку', callback_data=f'account:{protocol}:get_new_sub')
    else:
        btn1 = InlineKeyboardButton(text=f'🔑 Получить ключ', callback_data=f'account:{protocol}:get_new_key_{country}')
    markup.row(btn1)
    markup.row(btn_back)
    return markup


def payment_ukassa(price: int, chat_id: int):
    markup = InlineKeyboardMarkup()
    markup.add(
        InlineKeyboardButton(text="💳 Оплатить", callback_data=f'account:payment:details:{str(price)}:{str(chat_id)}'))
    markup.add(btn_back)
    return markup


def withdraw_funds(chat_id: int):
    markup = InlineKeyboardMarkup()
    markup.add(InlineKeyboardButton(text="🤑 Вывести деньги", callback_data=f'withdraw:{str(chat_id)}'))
    markup.add(btn_back)
    return markup

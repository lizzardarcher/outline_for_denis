from datetime import datetime

from django.conf import settings
from django.db import models


class TelegramUser(models.Model):
    join_date = models.DateField(db_index=True, auto_now_add=True, verbose_name='Присоединился')
    user_id = models.BigIntegerField(db_index=True, unique=True, verbose_name='user_id')
    username = models.CharField(db_index=True, max_length=255, blank=True, null=True, verbose_name='username')
    first_name = models.CharField(db_index=True, max_length=255, verbose_name='Имя')
    last_name = models.CharField(db_index=True, max_length=255, blank=True, null=True, verbose_name='Фамилия')
    photo_url = models.CharField(max_length=1000, default='', null=True, blank=True, verbose_name='Photo URL')
    is_banned = models.BooleanField(default=False, verbose_name='Забанен')
    balance = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name='Баланс для активации подписок')
    income = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name='Доход от реферальной программы')
    subscription_status = models.BooleanField(default=False, verbose_name='Статус подписки')
    subscription_expiration = models.DateField(default=None, blank=True, null=True, verbose_name='Дата окончания подписки')
    data_limit = models.BigIntegerField(verbose_name='Data Limit', blank=True, null=True, default=0)
    top_up_balance_listener = models.BooleanField(default=False, verbose_name='Top up balance listener')
    withdrawal_listener = models.BooleanField(default=False, verbose_name='Withdrawal listener')
    payment_method_id = models.CharField(max_length=1000, blank=True, null=True, default='', verbose_name='Payment Method ID')
    robokassa_recurring_parent_inv_id = models.CharField(
        max_length=32,
        blank=True,
        default='',
        verbose_name='RoboKassa InvId материнского счёта (рекуррент)',
        help_text='Успешный платёж с Recurring=true; для автосписаний — PreviousInvoiceID.',
    )

    cloudpayments_token = models.CharField(
        max_length=255,
        blank=True,
        default='',
        verbose_name='CloudPayments Token',
        help_text='Токен карты для tokens/charge (не payment_method_id ЮKassa).',
    )
    cloudpayments_account_id = models.CharField(
        max_length=255,
        blank=True,
        default='',
        verbose_name='CloudPayments AccountId',
        help_text='Стабильный AccountId в CP, tg:{user_id}.',
    )
    cloudpayments_channel = models.CharField(
        max_length=16,
        blank=True,
        default='',
        verbose_name='CloudPayments канал',
        help_text='bot или site — какой терминал/секрет использовать для рекуррента.',
    )
    cryptocloud_channel = models.CharField(
        max_length=16,
        blank=True,
        default='',
        verbose_name='CryptoCloud канал',
        help_text='bot или site — какой магазин использовать для рекуррентных инвойсов.',
    )
    permission_revoked = models.BooleanField(default=False, verbose_name='Самостоятельно отменил автоплатёж')

    last_special_month_offer_at = models.DateTimeField(
        blank=True,
        null=True,
        default=None,
        verbose_name='Последнее спецпредложение 1 месяц',
        help_text='Когда пользователь в последний раз оплатил (1 месяц special).',
    )
    next_payment_date = models.DateField(default=None, blank=True, null=True, verbose_name='Следующее списание')
    special_offer = models.ForeignKey('ReferralSpecialOffer', default=None, null=True, blank=True, db_index=True, on_delete=models.SET_NULL, related_name='special_offers', verbose_name='Специальные проценты')


    def has_saved_autopay(self) -> bool:
        """Есть сохранённый рекуррентный метод, даже если подписка уже истекла."""
        if (self.payment_method_id or '').strip():
            return True
        if (self.robokassa_recurring_parent_inv_id or '').strip():
            return True
        if (self.cloudpayments_token or '').strip():
            return True
        if (self.cryptocloud_channel or '').strip():
            return True
        return False

    def __str__(self):
        if not self.last_name:
            last_name = ''
        else:
            last_name = self.last_name
        if not self.first_name:
            first_name = ''
        else:
            first_name = self.first_name
        if not self.username:
            username = ''
        else:
            username = '@' + self.username
        if not self.subscription_status:
            subscription_status = '🛑'
        else:
            subscription_status = '✅'
        return f"{first_name} {last_name} {username} {subscription_status}"

    class Meta:
        verbose_name = 'Пользователь ТГ'
        verbose_name_plural = 'Пользователи ТГ'
        ordering = ['-join_date']

    def get_full_name(self):
        full_name = ''
        if self.first_name:
            full_name += f' {self.first_name} '
        elif self.last_name:
            full_name += f' {self.last_name} '
        return full_name


class UserProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile',
    )
    telegram_user = models.OneToOneField(TelegramUser, on_delete=models.SET_NULL, null=True, blank=True,
                                         related_name='user_profile')
    site_password_generated = models.BooleanField(
        default=False,
        verbose_name='Пароль для сайта выдан через бота'
    )

    def __str__(self):
        return self.user.username

    class Meta:
        verbose_name = 'Профиль пользователя'
        verbose_name_plural = 'Профили пользователей'


class TelegramReferral(models.Model):
    referrer = models.ForeignKey(TelegramUser, db_index=True, on_delete=models.CASCADE, related_name='given_referrals',
                                 verbose_name='Поделился ссылкой')
    referred = models.ForeignKey(TelegramUser, db_index=True, on_delete=models.CASCADE,
                                 related_name='received_referrals', verbose_name='Зарегистрирован по ссылке')
    level = models.IntegerField(default=0, verbose_name='Level')

    def __str__(self):
        return f"{self.referrer} {self.referred} [Ур. {str(self.level)}]"

    class Meta:
        verbose_name = 'Реферал'
        verbose_name_plural = 'Рефералы'
        unique_together = ('referrer', 'referred')


class ReferralTransaction(models.Model):
    referral = models.ForeignKey(TelegramReferral, db_index=True, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='referral_connection', verbose_name='Реферальная связь')
    transaction = models.ForeignKey('Transaction', db_index=True, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='transaction', verbose_name='Платёж')
    amount = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Количество')
    timestamp = models.DateTimeField(db_index=True, auto_now_add=True, verbose_name='Время')

    def __str__(self):
        return f'{str(self.referral.referrer)} от {str(self.referral.referred)} ({str(self.amount)}p.) {self.timestamp.strftime("%D-%m-%Y %H:%M")}'

    class Meta:
        verbose_name = 'Реферальное начисление'
        verbose_name_plural = 'Реферальные начисления'


class ReferralSpecialOffer(models.Model):
    especial_for_user = models.CharField(max_length=100, blank=True, null=True, verbose_name='Специально для пользователя (напишите username или Имя)')
    level_1_percentage = models.IntegerField(default=0, blank=False, null=False, verbose_name='Level 1 Percentage')
    level_2_percentage = models.IntegerField(default=0, blank=False, null=False, verbose_name='Level 2 Percentage')
    level_3_percentage = models.IntegerField(default=0, blank=False, null=False, verbose_name='Level 3 Percentage')
    level_4_percentage = models.IntegerField(default=0, blank=False, null=False, verbose_name='Level 4 Percentage')
    level_5_percentage = models.IntegerField(default=0, blank=False, null=False, verbose_name='Level 5 Percentage')

    def __str__(self):
        return f"{self.especial_for_user} ({self.level_1_percentage}%) ({self.level_2_percentage}%) ({self.level_3_percentage}%) ({self.level_4_percentage}%) ({self.level_5_percentage}%)"

    class Meta:
        verbose_name = 'Специальное предложение'
        verbose_name_plural = 'Специальные предложения'


class TelegramBot(models.Model):
    username = models.CharField(max_length=255, unique=True, verbose_name='Username')
    title = models.CharField(max_length=255, verbose_name='Название', blank=True, null=True)
    token = models.CharField(max_length=255, verbose_name='TG BOT Token', blank=True, null=True)
    created_at = models.DateField(auto_now_add=True, verbose_name='Создан')
    payment_system_api_key = models.CharField(default='', max_length=1000, blank=True, null=True,
                                              verbose_name='Payment system token')
    marzban_api_key = models.CharField(default='', max_length=1000, blank=True, null=True, verbose_name='MB token')
    vless_unane = models.CharField(default='', max_length=1000, blank=True, null=True, verbose_name='marzban username')
    vless_pwd = models.CharField(default='', max_length=1000, blank=True, null=True, verbose_name='marzban pwd')

    class Meta:
        verbose_name = 'Telegram Bot'
        verbose_name_plural = 'Telegram Bot'
        ordering = ['created_at']

    def __str__(self):
        return self.title


SIDE = (
    ('Приход средств', 'Приход средств'),
    ('Вывод средств', 'Вывод средств'),
)
DESCRIPTION = (
    ('1 MONTH', '1 месяц'), ('3 MONTH', '3 месяца'),
    ('6 MONTH', '6 месяцев'), ('1 YEAR', '1 год'),)

STATUS = (('pending', 'В ожидании'), ('succeeded', 'Успешно'), ('canceled', 'Отменено'), ('failed', 'Ошибка'),
          ('refunded', 'Возврат'), ('captured', 'Захвачено'))

PAYMENT_SYSTEM = (
    ('YooKassaBot', 'Юкасса Бот'),
    ('YooKassaSite', 'Юкасса Сайт'),
    ('RoboKassaBot', 'Робокасса Бот'),
    ('RoboKassaSite', 'Робокасса Сайт'),
    ('CryptoBotBot', 'Криптобот Бот'),
    ('CryptoBotSite', 'Криптобот Сайт'),
    ('CloudPaymentsBot', 'CloudPayments Бот'),
    ('CloudPaymentsSite', 'CloudPayments Сайт'),
    ('CryptoCloudBot', 'CryptoCloud Бот'),
    ('CryptoCloudSite', 'CryptoCloud Сайт'),
)


class Transaction(models.Model):
    income_info = models.ForeignKey('IncomeInfo', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='Доходы')
    user = models.ForeignKey(TelegramUser, on_delete=models.SET_NULL, null=True, blank=True,
                             verbose_name='Пользователь')
    amount = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='Количество')
    currency = models.CharField(max_length=100, blank=True, null=True, verbose_name='Валюта')
    timestamp = models.DateTimeField(auto_now_add=True, verbose_name='Время')
    side = models.CharField(max_length=100, blank=True, null=True, choices=SIDE, verbose_name='Направление транзакции')
    description = models.CharField(max_length=255, blank=True, null=True, default=None,
                                   verbose_name='Описание платежа')
    payment_id = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        default=None,
        verbose_name='ID операции во внешней ПС',
        help_text='ЮKassa: id платежа; RoboKassa: ID операции Robox из OpState при наличии.',
    )
    robokassa_invoice_id = models.CharField(
        max_length=32,
        blank=True,
        null=True,
        verbose_name='RoboKassa: номер счёта (InvId)',
    )
    robokassa_recurring_previous_inv_id = models.CharField(
        max_length=32,
        blank=True,
        null=True,
        verbose_name='RoboKassa: PreviousInvoiceID',
        help_text='У дочернего рекуррентного счёта — InvId материнского платежа.',
    )
    robokassa_is_recurring_parent = models.BooleanField(
        default=False,
        verbose_name='RoboKassa: материнский рекуррент (Recurring=true)',
    )
    paid = models.BooleanField(null=True, blank=True, default=False, verbose_name='Оплачено')
    status = models.CharField(max_length=50, choices=STATUS, default='pending', null=True, blank=True,
                              verbose_name='Статус')
    payment_system = models.CharField(max_length=255, blank=True, null=True, default='YooKassaBot', choices=PAYMENT_SYSTEM, verbose_name='Платёжная система')

    @property
    def is_recurring_autodebit(self):
        if (self.robokassa_recurring_previous_inv_id or '').strip():
            return True
        return 'рекуррент' in (self.description or '').lower()

    @property
    def lk_payment_type_label(self):
        if self.is_recurring_autodebit:
            return 'Автосписание'
        return 'Приобретение подписки'

    def __str__(self):
        if self.status == 'pending':
            return f"⌚ {self.amount} {self.timestamp.strftime('%D-%m-%Y')}"
        elif self.status == 'succeeded':
            return f"✅ {self.amount} {self.timestamp.strftime('%D-%m-%Y')}"
        elif self.status == 'canceled' or self.status == 'failed':
            return f"❌ {self.amount} {self.timestamp.strftime('%D-%m-%Y')}"
        else:
            return f"❔ {self.amount} {self.timestamp.strftime('%D-%m-%Y')}"

    class Meta:
        verbose_name = 'Транзакция'
        verbose_name_plural = 'Транзакции'


class VpnKey(models.Model):
    created_at = models.DateField(auto_now_add=True, verbose_name='Создано')
    server = models.ForeignKey(to='Server', on_delete=models.CASCADE, verbose_name='Сервер', blank=True, null=True)
    user = models.ForeignKey(TelegramUser, on_delete=models.CASCADE, verbose_name='Пользователь')

    key_id = models.CharField(max_length=1000, verbose_name='Key ID', unique=True, primary_key=True)
    name = models.CharField(max_length=255, verbose_name='Name', blank=True, null=True)
    password = models.CharField(max_length=255, verbose_name='Password', blank=True, null=True)
    port = models.IntegerField(verbose_name='Port', blank=True, null=True)
    method = models.CharField(max_length=255, verbose_name='Method', blank=True, null=True)
    access_url = models.CharField(max_length=2000, verbose_name='Access URL', blank=True, null=True)
    used_bytes = models.BigIntegerField(verbose_name='Used Bytes', blank=True, null=True)
    data_limit = models.BigIntegerField(verbose_name='Data Limit', blank=True, null=True)

    protocol = models.CharField(max_length=255, default='outline', verbose_name='Protocol', blank=True, null=True)

    def __str__(self):
        return f"{self.user} {self.access_url} ({self.created_at})"

    class Meta:
        verbose_name = 'VPN Ключ'
        verbose_name_plural = 'VPN Ключи'


class VpnSubscription(models.Model):
    PANEL_MARZBAN = "marzban"
    PANEL_CELERITY = "celerity"
    PANEL_CHOICES = (
        (PANEL_MARZBAN, "Marzban"),
        (PANEL_CELERITY, "Celerity"),
    )

    PROTOCOL_SS_VLESS = "ss_vless"
    PROTOCOL_HYSTERIA2 = "hysteria2"
    PROTOCOL_CHOICES = (
        (PROTOCOL_SS_VLESS, "SS / VLESS"),
        (PROTOCOL_HYSTERIA2, "Hysteria2"),
    )

    user = models.ForeignKey(
        TelegramUser,
        on_delete=models.CASCADE,
        related_name="vpn_subscriptions",
        verbose_name="Пользователь",
    )
    panel = models.CharField(max_length=16, choices=PANEL_CHOICES, verbose_name="Панель")
    protocol_group = models.CharField(
        max_length=16,
        choices=PROTOCOL_CHOICES,
        verbose_name="Тип подписки",
    )
    subscription_url = models.CharField(max_length=2000, verbose_name="Ссылка подписки")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Создано")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Обновлено")

    def __str__(self):
        return f"{self.user} {self.protocol_group} ({self.panel})"

    class Meta:
        verbose_name = "VPN подписка"
        verbose_name_plural = "VPN подписки"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "protocol_group"],
                name="uniq_vpnsubscription_user_protocol",
            ),
        ]


class Server(models.Model):

    NODE_ROLE_LEGACY = ""
    NODE_ROLE_OUTLINE = "outline"
    NODE_ROLE_VLESS = "vless"
    NODE_ROLE_HYSTERIA2 = "hysteria2"
    NODE_ROLE_CHOICES = (
        (NODE_ROLE_LEGACY, "все протоколы"),
        (NODE_ROLE_OUTLINE, "SS"),
        (NODE_ROLE_VLESS, "VLESS"),
        (NODE_ROLE_HYSTERIA2, "Hysteria2"),
    )

    hosting = models.CharField(max_length=1000, blank=True, null=True, verbose_name='Хостинг')

    ip_address = models.CharField(
        max_length=1000,
        blank=True,
        null=True,
        unique=True,
        verbose_name='IP Address',
        help_text='Один адрес можно завести только один раз, в том числе для другого протокола.',
        error_messages={'unique': 'Сервер с таким IP уже есть.'},
    )
    user = models.CharField(max_length=1000, blank=True, null=True, default='root', verbose_name='Пользователь')
    password = models.CharField(max_length=1000, blank=True, null=True, default='<PASSWORD>', verbose_name='Пароль')
    max_keys = models.IntegerField(default=200, blank=True, null=True, verbose_name='Лимит ключей', editable=False)
    keys_generated = models.IntegerField(default=0, blank=True, null=True, verbose_name='Ключей сгенерировано')
    is_active = models.BooleanField(default=True, verbose_name='Сервер Активен')
    created_at = models.DateField(auto_now_add=True, verbose_name='Дата создания')
    country = models.ForeignKey('Country', on_delete=models.CASCADE, null=True, blank=True, verbose_name='Страна')
    node_role = models.CharField(
        max_length=16,
        blank=True,
        default="",
        db_index=True,
        choices=NODE_ROLE_CHOICES,
        verbose_name="Протокол сервера",
        help_text=".",
    )
    is_activated_vless = models.BooleanField(editable=True, default=False,
                                             verbose_name='Панель Vless/SS')
    is_pasarguard_activated = models.BooleanField(
        editable=True,
        default=False,
        verbose_name='PasarGuard',
        help_text='.',
    )
    is_c3celeryty_activated = models.BooleanField(
        editable=True,
        default=False,
        verbose_name='Панель C3 Celeryty',
        help_text='.',
    )
    hysteria_tls_sni = models.CharField(
        max_length=255,
        blank=True,
        default='',
        verbose_name='Hysteria TLS SNI',
        help_text='.',
    )
    hysteria_pin_sha256 = models.CharField(
        max_length=64,
        blank=True,
        default='',
        verbose_name='Hysteria pinSHA256',
        help_text='.',
    )
    hysteria_cert_synced_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Hysteria cert sync',
        help_text='.',
    )

    def clean(self):
        super().clean()
        self.ip_address = self._normalized_ip(self.ip_address)

    def save(self, *args, **kwargs):
        self.ip_address = self._normalized_ip(self.ip_address)
        super().save(*args, **kwargs)

    @staticmethod
    def _normalized_ip(value):
        if value is None:
            return None
        value = str(value).strip()
        return value or None

    def __str__(self):
        return f"{self.hosting} ({self.created_at}) {self.country.name}"

    class Meta:
        verbose_name = 'VPN сервер'
        verbose_name_plural = 'VPN сервера'


class ServerRemoved(models.Model):
    original_id = models.IntegerField(verbose_name='ID сервера')
    hosting = models.CharField(max_length=1000, blank=True, null=True, verbose_name='Хостинг')
    ip_address = models.CharField(max_length=1000, blank=True, null=True, verbose_name='IP Address')
    user = models.CharField(max_length=1000, blank=True, null=True, verbose_name='Пользователь')
    password = models.CharField(max_length=1000, blank=True, null=True, verbose_name='Пароль')
    max_keys = models.IntegerField(blank=True, null=True, verbose_name='Лимит ключей')
    keys_generated = models.IntegerField(blank=True, null=True, verbose_name='Ключей сгенерировано')
    is_active = models.BooleanField(default=False, verbose_name='Сервер Активен')
    created_at = models.DateField(blank=True, null=True, verbose_name='Дата создания')
    country_name = models.CharField(max_length=100, blank=True, default='', verbose_name='Страна')
    country_name_for_app = models.CharField(max_length=100, blank=True, default='', verbose_name='Страна в приложении')
    node_role = models.CharField(max_length=16, blank=True, default='', verbose_name='Протокол сервера')
    is_activated_vless = models.BooleanField(default=False, verbose_name='Панель Vless/SS')
    is_pasarguard_activated = models.BooleanField(default=False, verbose_name='PasarGuard')
    is_c3celeryty_activated = models.BooleanField(default=False, verbose_name='Панель C3 Celeryty')
    hysteria_tls_sni = models.CharField(max_length=255, blank=True, default='', verbose_name='Hysteria TLS SNI')
    hysteria_pin_sha256 = models.CharField(max_length=64, blank=True, default='', verbose_name='Hysteria pinSHA256')
    hysteria_cert_synced_at = models.DateTimeField(blank=True, null=True, verbose_name='Hysteria cert sync')
    removed_at = models.DateTimeField(auto_now_add=True, verbose_name='Удалён')

    def __str__(self):
        when = self.removed_at.strftime("%Y-%m-%d") if self.removed_at else ""
        return f"{self.hosting or self.ip_address or self.original_id} ({when})"

    class Meta:
        verbose_name = 'Удалённый VPN сервер'
        verbose_name_plural = 'Удалённые VPN сервера'
        ordering = ('-removed_at', '-id')


class Country(models.Model):
    name = models.CharField(max_length=100, blank=True, null=True, verbose_name='Название страны')
    preset_id = models.IntegerField(null=True, blank=True, verbose_name='preset_id')
    is_active = models.BooleanField(default=True, null=True, blank=True, verbose_name='Активно')
    name_for_app = models.CharField(max_length=100, null=True, blank=True, default='', verbose_name='Name for app')

    def __str__(self):
        return f"{self.name_for_app}"

    class Meta:
        verbose_name = 'Страна'
        verbose_name_plural = 'Страны'


class GlobalSettings(models.Model):
    server_amount = models.IntegerField(blank=True, null=True, verbose_name='Количество сервероа')
    time_web_api_key = models.TextField(max_length=4000, blank=True, null=True, verbose_name='Time Web API Token')
    payment_system_api_key = models.CharField(max_length=1000, blank=True, null=True, verbose_name='Ukassa token')
    # prices = models.ForeignKey(to='Price', on_delete=models.CASCADE, null=True, blank=True, verbose_name='Prices')
    cloud_init = models.TextField(max_length=4000, blank=True, null=True, verbose_name='Cloud Init')
    data_limit = models.BigIntegerField(blank=True, null=True, verbose_name='Data Limit GB')
    os_id = models.IntegerField(blank=True, null=True, verbose_name='OS id')
    software_id = models.IntegerField(blank=True, null=True, verbose_name='Software id')

    def __str__(self):
        return f"НАСТРОЙКИ: Количество VPN серверов: {str(self.server_amount)}"

    class Meta:
        verbose_name = 'Настройки'
        verbose_name_plural = 'Настройки'


class ReferralSettings(models.Model):
    level_1_percentage = models.IntegerField(blank=True, null=True, verbose_name='Level 1 Percentage')
    level_2_percentage = models.IntegerField(blank=True, null=True, verbose_name='Level 2 Percentage')
    level_3_percentage = models.IntegerField(blank=True, null=True, verbose_name='Level 3 Percentage')
    level_4_percentage = models.IntegerField(blank=True, null=True, verbose_name='Level 4 Percentage')
    level_5_percentage = models.IntegerField(blank=True, null=True, verbose_name='Level 5 Percentage')

    def __str__(self):
        return f"Level 1 ({self.level_1_percentage}%) --- Level 2: ({self.level_2_percentage}%) --- Level 3 ({self.level_3_percentage}%) --- Level 4 ({self.level_4_percentage}%) --- Level 5 ({self.level_5_percentage}%)"

    class Meta:
        verbose_name = 'Настройки Рефералов'
        verbose_name_plural = 'Настройки Рефералов'


class IncomeInfo(models.Model):
    total_amount = models.DecimalField(blank=True, null=True, decimal_places=2, max_digits=10, verbose_name='Общий доход проекта')
    user_balance_total = models.DecimalField(blank=True, null=True, decimal_places=2, max_digits=10, verbose_name='Общий баланс всех пользователей')

    def __str__(self):
        return f'Доход проекта:  [ {str(self.total_amount)} (RUB) ]'

    class Meta:
        verbose_name = 'Доход'
        verbose_name_plural = 'Доходы'


class Price(models.Model):
    ru_1_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)
    ru_3_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)
    ru_6_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)
    ru_12_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)

    pol_1_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)
    pol_3_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)
    pol_6_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)
    pol_12_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)

    neth_1_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)
    neth_3_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)
    neth_6_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)
    neth_12_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)

    kaz_1_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)
    kaz_3_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)
    kaz_6_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)
    kaz_12_month = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2)

    def __str__(self):
        return 'Price'

    class Meta:
        verbose_name = 'Price'
        verbose_name_plural = 'Price'


class WithdrawalRequest(models.Model):
    user = models.ForeignKey(TelegramUser, on_delete=models.CASCADE, verbose_name='Пользователь')
    amount = models.DecimalField(blank=True, null=True, max_digits=10, decimal_places=2, verbose_name='Количество')
    status = models.BooleanField(default=False, verbose_name='Статус запроса о выводе средств')
    currency = models.CharField(blank=True, max_length=1000, verbose_name='Валюта')
    timestamp = models.DateTimeField(blank=True, null=True, verbose_name='Время')

    def __str__(self):
        return f'{self.user} - {self.amount.__str__()} {self.currency} {self.timestamp} - {self.status.__str__()}'

    def save(self, *args, **kwargs):
        if not self.status:
            super(WithdrawalRequest, self).save(*args, **kwargs)
        elif self.status:
            self.user.income = self.user.income - self.amount
            self.user.save()
            Transaction.objects.create(user=self.user, income_info=IncomeInfo.objects.get(pk=1),
                                       timestamp=datetime.now(), currency=self.currency, amount=self.amount,
                                       side='Вывод средств')
            super(WithdrawalRequest, self).save(*args, **kwargs)


    class Meta:
        verbose_name = 'Запрос на вывод средств'
        verbose_name_plural = 'Запросы на вывод средств'



LOG_LEVEL = (
    ('TRACE', 'TRACE'),
    ('DEBUG', 'DEBUG'),
    ('INFO', 'INFO'),
    ('WARNING', 'WARNING'),
    ('FATAL', 'FATAL'),
    ('SUCCESS', 'SUCCESS'),
)

LOG_CATEGORY = (
    ('payment', 'Платежи'),
    ('bot', 'Бот Telegram'),
    ('celery', 'Celery / фоновые задачи'),
    ('web', 'Сайт / личный кабинет'),
    ('vpn', 'VPN / ключи / Marzban / Celerity'),
    ('mtproxy', 'MTProto proxy'),
    ('admin', 'Админка / служебное'),
    ('other', 'Прочее'),
)



class Logging(models.Model):
    log_level = models.CharField(max_length=50, null=True, blank=True, choices=LOG_LEVEL, verbose_name='LOG LEVEL')
    category = models.CharField(
        max_length=32,
        choices=LOG_CATEGORY,
        default='other',
        db_index=True,
        verbose_name='Категория',
    )
    message = models.TextField(max_length=4000, null=True, blank=True, verbose_name='Сообщение')
    datetime = models.DateTimeField(auto_now_add=True, verbose_name='Время')
    user = models.ForeignKey(to='TelegramUser', null=True, blank=True, on_delete=models.SET_NULL, verbose_name='Аккаунт')

    def __str__(self):
        return f'[{self.log_level}] {self.message} [{str(self.datetime)}] [{self.user}]'

    class Meta:
        verbose_name = 'Лог'
        verbose_name_plural = 'Логи'

class Prices(models.Model):
    price_1 = models.PositiveIntegerField(null=True, blank=True, verbose_name='price for 1 month')
    price_2 = models.PositiveIntegerField(null=True, blank=True, verbose_name='price for 3 month')
    price_3 = models.PositiveIntegerField(null=True, blank=True, verbose_name='price for 6 month')
    price_4 = models.PositiveIntegerField(null=True, blank=True, verbose_name='price for 12 month')
    price_5 = models.PositiveIntegerField(null=True, blank=True, default=20, verbose_name='price for 3 days trial')
    price_special = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name='Price for 1 month special',
        help_text='Акция при отмене подписки: 1 месяц. Сумма должна отличаться от остальных цен.',
    )


    def __str__(self):
        return f'{self.price_1} / {self.price_2} / {self.price_3} / {self.price_4} / {self.price_5} / {self.price_special}'

    class Meta:
        verbose_name = 'Цена'
        verbose_name_plural = 'Цены'



class TelegramMessage(models.Model):
    """
    Модель сообщения для рассылки в Telegram.
    """
    STATUS_CHOICES = (
        ('sent', 'Отправлено'),
        ('sending', 'Отправляется'),
        ('cancelled', 'Отменено'),
        ('not_sent', 'Не отправлено'),
    )


    text = models.TextField(verbose_name='Текст сообщения')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Дата создания')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='not_sent', verbose_name='Статус рассылки')
    send_to_subscribed = models.BooleanField(default=False, verbose_name='Отправить подписанным')
    send_to_notsubscribed = models.BooleanField(default=False, verbose_name='Отправить не подписанным')
    counter = models.PositiveIntegerField(default=0, verbose_name='Обработано пользователей')

    def __str__(self):
        return f"Сообщение от {self.created_at.strftime('%Y-%m-%d %H:%M:%S')} [{self.status}] [Отправлено: {str(self.counter)} пользователям]"

    class Meta:
        verbose_name = 'Сообщение Telegram'
        verbose_name_plural = 'Сообщения Telegram'
        ordering = ['-created_at']


class SiteNotification(models.Model):
    title = models.CharField(max_length=255, verbose_name='Заголовок')
    message = models.TextField(verbose_name='Текст уведомления')
    is_active = models.BooleanField(default=True, verbose_name='Активно')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name='Создано')
    starts_at = models.DateTimeField(blank=True, null=True, db_index=True, verbose_name='Показывать с')
    expires_at = models.DateTimeField(blank=True, null=True, db_index=True, verbose_name='Показывать до')

    class Meta:
        verbose_name = 'Уведомление сайта'
        verbose_name_plural = 'Уведомления сайта'
        ordering = ['-id']

    def __str__(self):
        return f'#{self.id} {self.title}'


class SiteNotificationState(models.Model):
    user = models.OneToOneField(
        TelegramUser,
        on_delete=models.CASCADE,
        related_name='site_notification_state',
        verbose_name='Пользователь',
    )
    last_seen_notification_id = models.PositiveBigIntegerField(
        default=0,
        db_index=True,
        verbose_name='ID последнего прочитанного уведомления',
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Обновлено')

    class Meta:
        verbose_name = 'Состояние уведомлений пользователя'
        verbose_name_plural = 'Состояния уведомлений пользователей'

    def __str__(self):
        return f'{self.user} -> seen: {self.last_seen_notification_id}'

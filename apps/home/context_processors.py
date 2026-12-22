from bot.main.vpn_access_mode import subscription_link_enabled as _subscription_link_enabled


def subscription_link_enabled(request):
    return {"subscription_link_enabled": _subscription_link_enabled()}


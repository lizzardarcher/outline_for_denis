import sys
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.dashboard.views import ProfileView
from apps.home.views import AppLinksView, InstructionView, RuSitesView
from bot.models import Prices, ReferralSettings, TelegramUser, UserProfile


HIDDEN_PATHS = ("/instruction/", "/app_links/", "/outline_links/", "/ru-sites/")
BOT_UTILS_DIR = Path(__file__).resolve().parents[2] / "bot" / "main" / "utils"


class HiddenGuidesPagesTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.prices = Prices.objects.create(
            id=1,
            price_1=250,
            price_2=720,
            price_3=1350,
            price_4=2500,
            price_5=25,
        )

    def _request(self, path="/"):
        request = self.factory.get(path)
        request.user = AnonymousUser()
        return request

    def _render(self, template, extra=None, path="/"):
        context = extra or {}
        return render_to_string(template, context, request=self._request(path))

    def _assert_no_hidden_links(self, html):
        for path in HIDDEN_PATHS:
            self.assertNotIn(path, html)
        self.assertNotIn("> Инструкция <", html)
        self.assertNotIn(">Инструкция<", html)

    def test_public_pages_do_not_link_to_guides(self):
        pages = {
            "home/index.html": {"prices": self.prices, "servers": []},
            "home/faq.html": {},
            "home/documents.html": {},
            "home/about.html": {},
            "home/price.html": {"prices": self.prices},
            "home/sections/header.html": {},
            "home/sections/info.html": {},
        }
        for template, context in pages.items():
            html = self._render(template, context)
            self._assert_no_hidden_links(html)

    def test_instruction_and_apps_are_public_without_login(self):
        instruction_request = self._request("/instruction/")
        ru_sites_request = self._request("/ru-sites/")
        apps_request = self._request("/app_links/")
        instruction = InstructionView.as_view()(instruction_request)
        ru_sites = RuSitesView.as_view()(ru_sites_request)
        apps = AppLinksView.as_view()(apps_request)
        instruction.render()
        ru_sites.render()
        apps.render()

        self.assertEqual(instruction.status_code, 200)
        self.assertEqual(ru_sites.status_code, 200)
        self.assertEqual(apps.status_code, 200)
        instruction_html = instruction.content.decode("utf-8")
        ru_sites_html = ru_sites.content.decode("utf-8")
        apps_html = apps.content.decode("utf-8")
        self.assertIn("Инструкция по подключению", instruction_html)
        self.assertIn("Добавьте", instruction_html)
        self.assertNotIn("Не открываются российские сайты через VPN?", instruction_html)
        self.assertIn("Не открываются российские сайты через VPN?", ru_sites_html)
        self.assertIn("noindex, nofollow", instruction_html)
        self.assertIn("noindex, nofollow", ru_sites_html)
        self.assertIn("Приложения для подключения", apps_html)
        self.assertIn("Happ", apps_html)
        self.assertIn("noindex, nofollow", apps_html)
        self.assertEqual(instruction["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(ru_sites["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(apps["X-Robots-Tag"], "noindex, nofollow")
        self.assertEqual(instruction["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(ru_sites["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(apps["X-Frame-Options"], "SAMEORIGIN")

    def test_outline_links_redirects_to_app_links(self):
        response = self.client.get(reverse("outline_links"), secure=True)
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], reverse("app_links"))


class CabinetGuidesEmbedTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.django_user = User.objects.create_user(username="guide-user", password="secret")
        self.telegram_user = TelegramUser.objects.create(
            user_id=303,
            username="guide-user",
            first_name="Guide",
            subscription_status=True,
        )
        UserProfile.objects.create(user=self.django_user, telegram_user=self.telegram_user)
        Prices.objects.create(
            id=1,
            price_1=250,
            price_2=720,
            price_3=1350,
            price_4=2500,
            price_5=25,
        )
        ReferralSettings.objects.create(
            pk=1,
            level_1_percentage=10,
            level_2_percentage=5,
            level_3_percentage=3,
            level_4_percentage=2,
            level_5_percentage=1,
        )
        self.factory = RequestFactory()

    def test_anonymous_cabinet_requires_login(self):
        response = self.client.get(reverse("profile"), secure=True)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/auth/accounts/login/", response["Location"])

    def test_cabinet_embeds_instruction_and_apps(self):
        request = self.factory.get("/dashboard/profile/")
        request.user = self.django_user
        view = ProfileView()
        view.request = request
        view.kwargs = {}
        html = render_to_string("dashboard/index.html", view.get_context_data(), request=request)
        self.assertIn("Инструкция по подключению", html)
        self.assertIn("Добавьте", html)
        self.assertIn('data-src="/ru-sites/"', html)
        self.assertIn('data-src="/app_links/"', html)
        self.assertIn('id="tab-instruction"', html)
        self.assertIn('id="tab-ru-sites"', html)
        self.assertIn('id="tab-app-links"', html)
        self.assertNotIn('data-src="/instruction/"', html)
        instruction_pos = html.find('id="tab-instruction"')
        ru_sites_pos = html.find('id="tab-ru-sites"')
        faq_pos = html.find('id="tab-faq"')
        self.assertTrue(instruction_pos < ru_sites_pos < faq_pos)



class BotGuideLinksTests(TestCase):
    def _download_urls(self, markup):
        return [
            button.url
            for row in markup.download_app().keyboard
            for button in row
            if getattr(button, "url", None)
        ]

    def _assert_current_download_buttons(self, markup):
        download_urls = self._download_urls(markup)
        self.assertTrue(any(url.endswith("/app_links/") for url in download_urls))
        self.assertIn(markup.HAPP_IOS_URL, download_urls)
        self.assertIn(markup.HAPP_ANDROID_APK_URL, download_urls)
        self.assertIn(markup.HIDDIFY_ANDROID_PLAY_URL, download_urls)
        self.assertIn(markup.V2RAYNG_ANDROID_URL, download_urls)
        self.assertIn(markup.V2RAYTUN_ANDROID_APK_URL, download_urls)
        self.assertIn(markup.HAPP_WINDOWS_URL, download_urls)
        self.assertIn(markup.HIDDIFY_WINDOWS_URL, download_urls)
        self.assertIn(markup.HIDDIFY_LINUX_URL, download_urls)
        self.assertFalse(any("outline" in url.lower() for url in download_urls))
        self.assertFalse(any("InvisibleMan" in url for url in download_urls))
        self.assertFalse(any("snapcraft.io/v4freedom" in url for url in download_urls))

    @override_settings(SUBSCRIPTION_LINK=True)
    def test_help_and_download_point_to_new_pages(self):
        sys.path.insert(0, str(BOT_UTILS_DIR))
        import markup

        help_urls = [
            button.url
            for row in markup.help_markup().keyboard
            for button in row
            if getattr(button, "url", None)
        ]

        self.assertTrue(any(url.endswith("/instruction/") for url in help_urls))
        self.assertTrue(any(url.endswith("/ru-sites/") for url in help_urls))
        self.assertTrue(any(url.endswith("/app_links/") for url in help_urls))
        self.assertFalse(any("/outline_links/" in url for url in help_urls))
        self._assert_current_download_buttons(markup)

    @override_settings(SUBSCRIPTION_LINK=False)
    def test_key_mode_download_buttons_match_current_apps(self):
        sys.path.insert(0, str(BOT_UTILS_DIR))
        import markup

        self._assert_current_download_buttons(markup)

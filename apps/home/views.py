import logging
from django.utils.decorators import method_decorator
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.generic import RedirectView, TemplateView


from bot.models import Prices, Server

logger = logging.getLogger(__name__)


class HomeView(TemplateView):
    template_name = 'home/index.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['prices'] = Prices.objects.get(pk=1)
        context['servers'] = Server.objects.filter(is_active=True).values_list('country__name_for_app', flat=True).distinct()
        return context

class AboutView(TemplateView):
    template_name = 'home/about.html'

class PriceView(TemplateView):
    template_name = 'home/price.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['prices'] = Prices.objects.get(pk=1)
        return context


class OfertaView(TemplateView):
    template_name = 'home/oferta.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['prices'] = Prices.objects.get(pk=1)
        return context

class PolicyView(TemplateView):
    template_name = 'home/policy.html'


class UserAgreementView(TemplateView):
    template_name = 'home/user_agreement.html'


class PersonalDataConsentView(TemplateView):
    template_name = 'home/personal_data_consent.html'

class DocumentsView(TemplateView):
    template_name = 'home/documents.html'


class NoIndexEmbeddableView(TemplateView):
    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        response['X-Robots-Tag'] = 'noindex, nofollow'
        return response


@method_decorator(xframe_options_sameorigin, name='dispatch')
class InstructionView(NoIndexEmbeddableView):
    template_name = 'home/sections/sub-connect-guide.html'


@method_decorator(xframe_options_sameorigin, name='dispatch')
class RuSitesView(NoIndexEmbeddableView):
    template_name = 'dashboard/includes/rus_no_vpn_instruction.html'


class FaqView(TemplateView):
    template_name = 'home/faq.html'


class LoginView(TemplateView):
    template_name = 'account/login.html'


class ContactsView(TemplateView):
    template_name = 'home/contacts.html'


class AdvantagesView(TemplateView):
    template_name = 'home/advantages.html'


class SiteMapView(TemplateView):
    template_name = 'home/sitemap.html'


@method_decorator(xframe_options_sameorigin, name='dispatch')
class AppLinksView(NoIndexEmbeddableView):
    template_name = 'dashboard/includes/app_list_current.html'


class OutlineLinksRedirectView(RedirectView):
    pattern_name = 'app_links'
    permanent = True


class RobotsTXTView(TemplateView):
    template_name = 'robots.txt'


class SitemapXMLView(TemplateView):
    template_name = 'sitemap.xml'


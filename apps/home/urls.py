from django.urls import path

from apps.home import views


urlpatterns = [
    path('', views.HomeView.as_view(), name='home'),
    path('about/', views.AboutView.as_view(), name='about'),
    path('price/', views.PriceView.as_view(), name='price'),
    path('contacts/', views.ContactsView.as_view(), name='contacts'),
    path('oferta/', views.OfertaView.as_view(), name='oferta'),
    path('policy/', views.PolicyView.as_view(), name='policy'),
    path('user-agreement/', views.UserAgreementView.as_view(), name='user_agreement'),
    path('personal-data-consent/', views.PersonalDataConsentView.as_view(), name='personal_data_consent'),
    path('documents/', views.DocumentsView.as_view(), name='documents'),
    path('instruction/', views.InstructionView.as_view(), name='instruction'),
    path('ru-sites/', views.RuSitesView.as_view(), name='ru_sites'),
    path('faq/', views.FaqView.as_view(), name='faq'),
    path('advantages/', views.AdvantagesView.as_view(), name='advantages'),
    path('site_map/', views.SiteMapView.as_view(), name='site_map'),
    path('app_links/', views.AppLinksView.as_view(), name='app_links'),
    path('outline_links/', views.OutlineLinksRedirectView.as_view(), name='outline_links'),
    path('robots.txt', views.RobotsTXTView.as_view(content_type="text/plain"), name='robots.txt'),
    # path('sitemap.xml/', views.SitemapXMLView.as_view(content_type="text/plain"), name='sitemap'),
]
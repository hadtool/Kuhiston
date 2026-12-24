"""Маршруты проекта."""

from django.conf import settings
from django.conf.urls.i18n import i18n_patterns
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path, re_path
from django.views.static import serve

from places import api, views
from places.sitemaps import SITEMAPS
from routes import api as routes_api

from booking.views import short_link
from live.views import api_live
from users.forms import LimitedAdminAuthenticationForm

from . import brand, pwa

admin.site.site_header = admin.site.site_title = brand.APP_NAME
admin.site.login_form = LimitedAdminAuthenticationForm

# Не зависят от языка.
urlpatterns = [
    path('sw.js', pwa.service_worker, name='service_worker'),
    path('robots.txt', pwa.robots, name='robots'),
    path('sitemap.xml', sitemap, {'sitemaps': SITEMAPS}, name='sitemap'),
    path('api/live.json', api_live, name='api-live'),
    path('b/<int:pk>/', short_link, name='short_link'),
    path('admin/', admin.site.urls),
    path('i18n/', include('django.conf.urls.i18n')),
]

# Русский — без приставки, остальные языки: /en/…, /tg/…. Иначе поисковик видит
# только одну версию сайта, а ссылка другу открывается не на том языке.
urlpatterns += i18n_patterns(
    path('', views.home, name='home'),
    path('donate/', views.donate, name='donate'),
    path('sos/', views.sos, name='sos'),
    path('start/', views.first_visit, name='first'),
    path('before/', views.before_trip, name='before'),
    path('privacy/', views.privacy, name='privacy'),
    path('more/', views.more, name='more'),
    path('me/', views.passport, name='passport'),
    path('manifest.webmanifest', pwa.manifest, name='manifest'),
    path('offline/', pwa.offline, name='offline'),
    path('api/places/', api.PlaceListView.as_view(), name='api-places-list'),
    path('api/places/<int:pk>/', api.PlaceDetailView.as_view(), name='api-places-detail'),
    path('api/route/simple/', api.SimpleRouteView.as_view(), name='api-route-simple'),
    path('api/route/path/', api.RoutePathView.as_view(), name='api-route-path'),
    path('api/places/<int:pk>/weather/', api.PlaceWeatherView.as_view(), name='api-place-weather'),
    path('api/route/navigation/', api.NavigationRouteView.as_view(), name='api-route-navigation'),
    path('api/routes/', routes_api.RouteListView.as_view(), name='api-routes-list'),
    path('api/routes/<int:pk>/', routes_api.RouteDetailView.as_view(), name='api-routes-detail'),
    path('api/places/<int:pk>/reviews/', api.PlaceReviewsView.as_view(), name='api-place-reviews'),
    path('api/offline/regions/', api.OfflineRegionsView.as_view(), name='api-offline-regions'),
    path('api/offline/regions/<int:pk>/', api.OfflineRegionBundleView.as_view(), name='api-offline-region-bundle'),
    path('api/categories/', api.CategoryListView.as_view(), name='api-categories'),
    path('routes/', include('routes.urls')),
    path('roads/', include('roads.urls')),
    path('companions/', include('companions.urls')),
    path('tours/', include('tours.urls')),
    path('live/', include('live.urls')),
    path('rides/', include('rides.urls')),
    path('hosting/', include('hosting.urls')),
    path('chat/', include('chat.urls')),
    path('hitch/', include('hitch.urls')),
    path('booking/', include('booking.urls')),
    path('', include('places.urls')),
    path('', include('trips.urls')),
    path('users/', include('users.urls')),
    prefix_default_language=False,
)

# Фото мест. WhiteNoise раздаёт только статику, а отдельного хранилища у MVP нет,
# поэтому в продакшене файлы тоже отдаёт Django (см. ISSUES.md про диск Render).
urlpatterns += [
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
]

"""Маршруты проекта."""

from django.conf import settings
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path, re_path
from django.views.static import serve

from places import api, views
from places.sitemaps import SITEMAPS
from routes import api as routes_api

from . import pwa

urlpatterns = [
    path('', views.home, name='home'),
    path('donate/', views.donate, name='donate'),
    path('sos/', views.sos, name='sos'),
    path('me/', views.passport, name='passport'),
    path('sw.js', pwa.service_worker, name='service_worker'),
    path('manifest.webmanifest', pwa.manifest, name='manifest'),
    path('offline/', pwa.offline, name='offline'),
    path('robots.txt', pwa.robots, name='robots'),
    path('sitemap.xml', sitemap, {'sitemaps': SITEMAPS}, name='sitemap'),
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
    path('booking/', include('booking.urls')),
    path('', include('places.urls')),
    path('', include('trips.urls')),
    path('users/', include('users.urls')),
    path('admin/', admin.site.urls),
    path('i18n/', include('django.conf.urls.i18n')),
]

# Фото мест. WhiteNoise раздаёт только статику, а отдельного хранилища у MVP нет,
# поэтому в продакшене файлы тоже отдаёт Django (см. ISSUES.md про диск Render).
urlpatterns += [
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
]

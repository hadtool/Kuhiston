from django.urls import path

from . import views

app_name = "live"

urlpatterns = [
    path("", views.live_map, name="map"),
    path("checkin/", views.checkin, name="checkin"),
    path("forget/", views.forget, name="forget"),
    path("link/", views.link_change, name="link"),
    path("with/<str:token>/", views.family, name="family"),
]

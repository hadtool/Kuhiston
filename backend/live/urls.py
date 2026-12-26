from django.urls import path

from . import views

app_name = "live"

urlpatterns = [
    path("", views.live_map, name="map"),
    path("checkin/", views.checkin, name="checkin"),
    path("forget/", views.forget, name="forget"),
    path("link/", views.link_change, name="link"),
    path("return/", views.safe_return, name="return"),
    path("return/done/", views.safe_return_done, name="return_done"),
    path("return/remind/", views.safe_return_remind, name="return_remind"),
    path("with/<str:token>/remind/", views.family_remind, name="family_remind"),
    path("answer/", views.answer, name="answer"),
    path("answer/stop/", views.answer_stop, name="answer_stop"),
    path("with/<str:token>/", views.family, name="family"),
]

from django.urls import path

from . import views

app_name = "booking"

urlpatterns = [
    path("", views.object_list, name="object_list"),
    path("object/<int:pk>/", views.object_detail, name="object_detail"),
    path("add/", views.object_add, name="object_add"),
    path("object/<int:pk>/edit/", views.object_edit, name="object_edit"),
    path("object/<int:pk>/poster/", views.poster, name="poster"),
    path("object/<int:pk>/toggle/", views.object_toggle, name="object_toggle"),
    path("mine/", views.my_requests, name="my_requests"),
    path("mine/<int:pk>/cancel/", views.cancel_request, name="cancel_request"),
    path("mine/<int:pk>/remind/", views.remind_owner, name="remind_owner"),
    path("mine/<int:pk>/review/", views.review_add, name="review_add"),
    path("request/<int:pk>/calendar.ics", views.request_calendar, name="request_calendar"),
    path("my/", views.my_panel, name="my_panel"),
    path("my/<int:pk>/<str:status>/", views.set_status, name="set_status"),
]

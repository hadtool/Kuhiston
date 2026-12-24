from django.urls import path

from . import views

app_name = "companions"

urlpatterns = [
    path("", views.post_list, name="list"),
    path("add/", views.post_add, name="add"),
    path("<int:pk>/contact/", views.post_contact, name="contact"),
    path("<int:pk>/close/", views.post_close, name="close"),
    path("<int:pk>/report/", views.post_report, name="report"),
]

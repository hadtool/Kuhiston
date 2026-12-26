from django.urls import path

from . import views

app_name = "push"

urlpatterns = [
    path("latest/", views.latest, name="latest"),
    path("key/", views.key, name="key"),
    path("save/", views.save, name="save"),
    path("remove/", views.remove, name="remove"),
]

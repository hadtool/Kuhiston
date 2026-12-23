from django.urls import path

from . import views

app_name = "roads"

urlpatterns = [path("", views.road_list, name="list")]

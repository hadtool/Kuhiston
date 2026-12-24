from django.urls import path

from . import views

app_name = "hitch"

urlpatterns = [
    path("", views.post_list, name="list"),
    path("add/<slug:kind>/", views.post_add, name="add"),
    path("car/", views.driver_edit, name="driver"),
    path("mine/", views.mine, name="mine"),
    path("<int:pk>/propose/", views.propose, name="propose"),
    path("<int:pk>/close/", views.post_close, name="close"),
    path("ride/<int:pk>/report/", views.report, name="report"),
    path("ride/<int:pk>/<slug:action>/", views.step, name="step"),
]

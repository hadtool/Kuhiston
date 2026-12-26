from django.urls import path

from . import views

app_name = "together"

urlpatterns = [
    path("", views.mine, name="mine"),
    path("new/", views.create, name="create"),
    path("<str:token>/", views.board, name="board"),
    path("<str:token>/delete/", views.delete, name="delete"),
]

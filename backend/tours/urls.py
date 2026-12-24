from django.urls import path, re_path

from . import views

app_name = "tours"

urlpatterns = [
    path("", views.tour_list, name="list"),
    path("<int:pk>/", views.tour_detail, name="detail"),
    path("agency/<int:pk>/", views.agency_detail, name="agency"),
    path("agency/", views.agency_edit, name="agency_edit"),
    path("cabinet/", views.cabinet, name="cabinet"),
    path("cabinet/add/", views.tour_edit, name="add"),
    path("cabinet/<int:pk>/", views.tour_edit, name="edit"),
    path("cabinet/<int:pk>/dates/", views.dates, name="dates"),
    path("cabinet/<int:pk>/toggle/", views.tour_toggle, name="toggle"),
    path("cabinet/dates/<int:pk>/delete/", views.date_delete, name="date_delete"),
    re_path(r"^cabinet/requests/(?P<pk>\d+)/(?P<answer>confirm|reject)/$", views.request_answer, name="answer"),
    path("requests/<int:pk>/cancel/", views.request_cancel, name="cancel"),
]

from django.urls import path, re_path

from . import views

app_name = "hosting"

urlpatterns = [
    path("", views.host_list, name="list"),
    path("<int:pk>/", views.host_detail, name="detail"),
    path("me/", views.host_edit, name="edit"),
    path("me/toggle/", views.host_toggle, name="toggle"),
    path("requests/", views.requests_page, name="requests"),
    re_path(r"^requests/(?P<pk>\d+)/(?P<answer>accept|decline)/$", views.request_answer, name="answer"),
    path("requests/<int:pk>/cancel/", views.request_cancel, name="cancel"),
    path("requests/<int:pk>/review/", views.review_add, name="review"),
    path("requests/<int:pk>/report/", views.report, name="report"),
]

from django.urls import path

from . import views

app_name = "trips"

urlpatterns = [
    path("plan/", views.plan_page, name="plan"),
    path("plan/gpx/", views.plan_gpx, name="plan_gpx"),
    path("api/plan/", views.PlanView.as_view(), name="api_plan"),
    path("api/routes/<int:pk>/gpx/", views.route_gpx, name="route_gpx"),
]

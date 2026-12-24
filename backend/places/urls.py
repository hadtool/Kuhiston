from django.urls import path

from . import views

app_name = "places"

urlpatterns = [
    path("places/", views.place_list, name="list"),
    path("places/<int:pk>/", views.place_detail, name="detail"),
    path("regions/<slug:code>/", views.region_detail, name="region"),
    path("guide/<slug:country>/<slug:code>/", views.collection_detail, name="collection"),
    path("volunteer/", views.volunteers, name="volunteers"),
    path("volunteer/places/add/", views.volunteer_place_add, name="volunteer_place_add"),
    path("volunteer/places/<int:pk>/", views.volunteer_place_add, name="volunteer_place_edit"),
]

from django.urls import path

from . import views

app_name = "chat"

urlpatterns = [
    path("", views.conversation_list, name="list"),
    path("ask/<slug:kind>/<int:pk>/", views.ask, name="ask"),
    path("<int:pk>/", views.conversation, name="detail"),
    path("<int:pk>/feed/", views.feed, name="feed"),
    path("<int:pk>/clear/", views.clear, name="clear"),
    path("<int:pk>/block/", views.block, name="block"),
    path("<int:pk>/report/", views.report, name="report"),
    path("unblock/<int:pk>/", views.unblock, name="unblock"),
    path("photo/<int:pk>/", views.photo, name="photo"),
]

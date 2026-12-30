from django.urls import path

from . import views

app_name = "licence"

urlpatterns = [
    path("", views.install, name="install"),
]

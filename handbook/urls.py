from django.urls import path

from . import views

app_name = "handbook"

urlpatterns = [
    path("", views.index, name="index"),
    path("screens/", views.screens, name="screens"),
    path("roles/", views.roles, name="roles"),
    path("<slug:slug>/", views.section, name="section"),
]

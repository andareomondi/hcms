from django.urls import path

from . import views

app_name = "nursing"

urlpatterns = [
    path("", views.census, name="census"),
    path("patient/<uuid:pk>/", views.patient, name="patient"),
    path("patient/<uuid:pk>/observe/", views.observe, name="observe"),
    path("patient/<uuid:pk>/administer/", views.administer, name="administer"),
]

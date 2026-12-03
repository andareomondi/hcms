from django.urls import path

from . import views

app_name = "claims"

urlpatterns = [
    path("", views.claim_list, name="list"),
    path("prepare/", views.prepare, name="prepare"),
    path("<uuid:pk>/act/", views.act, name="act"),
]

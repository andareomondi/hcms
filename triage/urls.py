from django.urls import path

from . import views

app_name = "triage"

urlpatterns = [
    path("", views.queue, name="queue"),
    path("open/<uuid:patient_pk>/", views.open_visit, name="open"),
    path("triage/<uuid:pk>/", views.triage_form, name="triage_form"),
    path("call/", views.call_next, name="call_next"),
    path("complete/<uuid:pk>/", views.complete, name="complete"),
    path("cancel/<uuid:pk>/", views.cancel, name="cancel"),
]

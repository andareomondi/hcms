from django.urls import path

from . import views

app_name = "surgery"

urlpatterns = [
    path("", views.theatre_list, name="list"),
    path("case/<uuid:pk>/", views.case_detail, name="case"),
    path("case/<uuid:pk>/checklist/", views.checklist, name="checklist"),
    path("case/<uuid:pk>/start/", views.start, name="start"),
    path("case/<uuid:pk>/complete/", views.complete, name="complete"),
    path("case/<uuid:pk>/stop/", views.stop, name="stop"),
    path("book/<uuid:encounter_pk>/", views.book, name="book"),
    path("catalogue/", views.catalogue, name="catalogue"),
    path("catalogue/procedure/save/", views.save_procedure, name="save_procedure"),
    path("catalogue/procedure/<uuid:pk>/save/", views.save_procedure, name="update_procedure"),
    path("catalogue/theatre/save/", views.save_theatre, name="save_theatre"),
]

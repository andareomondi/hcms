from django.urls import path

from . import views

app_name = "radiology"

urlpatterns = [
    path("", views.worklist, name="worklist"),
    path("order/<uuid:pk>/action/", views.action, name="action"),
    path("catalogue/", views.catalogue, name="catalogue"),
    path("order/<uuid:pk>/cancel/", views.cancel, name="cancel"),
    path("order/<uuid:pk>/credit/", views.approve_credit, name="approve_credit"),
    path("order/<uuid:pk>/study/", views.add_study, name="add_study"),
    path("study/<uuid:pk>/file/", views.study_file, name="study_file"),
    path("catalogue/save/", views.save_procedure, name="save_procedure"),
    path("catalogue/<uuid:pk>/save/", views.save_procedure, name="update_procedure"),
]

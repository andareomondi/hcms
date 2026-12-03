from django.urls import path

from . import views

app_name = "radiology"

urlpatterns = [
    path("", views.worklist, name="worklist"),
    path("order/<uuid:pk>/action/", views.action, name="action"),
    path("catalogue/", views.catalogue, name="catalogue"),
    path("catalogue/save/", views.save_procedure, name="save_procedure"),
    path("catalogue/<uuid:pk>/save/", views.save_procedure, name="update_procedure"),
]

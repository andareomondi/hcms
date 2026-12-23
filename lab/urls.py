from django.urls import path

from . import views

app_name = "lab"

urlpatterns = [
    path("", views.worklist, name="worklist"),
    path("order/<uuid:pk>/", views.order_detail, name="order_detail"),
    path("order/<uuid:pk>/action/", views.action, name="action"),
    path("catalogue/", views.catalogue, name="catalogue"),
    path("order/<uuid:pk>/label/", views.order_label, name="order_label"),
    path("visit/<uuid:pk>/print/", views.encounter_print, name="encounter_print"),
    path("catalogue/save/", views.save_test, name="save_test"),
    path("catalogue/<uuid:pk>/save/", views.save_test, name="update_test"),
]

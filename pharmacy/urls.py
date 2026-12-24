from django.urls import path

from . import views

app_name = "pharmacy"

urlpatterns = [
    path("", views.worklist, name="worklist"),
    path("prescription/<uuid:pk>/dispense/", views.dispense, name="dispense"),
    path("stock/", views.stock, name="stock"),
    path("stock/serials/", views.serials, name="serials"),
    path("prescription/<uuid:pk>/check/", views.check_dispense, name="check_dispense"),
    path("dispense/<uuid:pk>/label/", views.dispense_label, name="dispense_label"),
    path("adjustment/<uuid:pk>/decide/", views.decide_adjustment, name="decide_adjustment"),
    path("medicine/save/", views.save_medicine, name="save_medicine"),
    path("medicine/<uuid:pk>/save/", views.save_medicine, name="update_medicine"),
    path("medicine/<uuid:pk>/receive/", views.receive, name="receive"),
    path("batch/<uuid:pk>/change/", views.change_stock, name="change_stock"),
]

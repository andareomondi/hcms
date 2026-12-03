from django.urls import path

from . import views

app_name = "pharmacy"

urlpatterns = [
    path("", views.worklist, name="worklist"),
    path("prescription/<uuid:pk>/dispense/", views.dispense, name="dispense"),
    path("stock/", views.stock, name="stock"),
    path("medicine/save/", views.save_medicine, name="save_medicine"),
    path("medicine/<uuid:pk>/save/", views.save_medicine, name="update_medicine"),
    path("medicine/<uuid:pk>/receive/", views.receive, name="receive"),
    path("batch/<uuid:pk>/change/", views.change_stock, name="change_stock"),
]

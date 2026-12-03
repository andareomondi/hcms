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
    path("case/<uuid:pk>/record/<slug:what>/", views.record, name="record"),
    path("book/<uuid:encounter_pk>/", views.book, name="book"),
    path("catalogue/", views.catalogue, name="catalogue"),
    path("stock/", views.stock, name="stock"),
    path("stock/item/save/", views.save_stock_item, name="save_stock_item"),
    path("stock/item/<uuid:pk>/receive/", views.receive_stock, name="receive_stock"),
    path("stock/batch/<uuid:pk>/adjust/", views.adjust_stock, name="adjust_stock"),
    path("case/<uuid:pk>/use-stock/", views.use_stock, name="use_stock"),
    path("catalogue/procedure/save/", views.save_procedure, name="save_procedure"),
    path("catalogue/procedure/<uuid:pk>/save/", views.save_procedure, name="update_procedure"),
    path("catalogue/theatre/save/", views.save_theatre, name="save_theatre"),
]

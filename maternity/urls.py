from django.urls import path

from . import views

app_name = "maternity"

urlpatterns = [
    path("", views.pregnancy_list, name="list"),
    path("open/", views.open_pregnancy, name="open"),
    path("<uuid:pk>/", views.detail, name="detail"),
    path("<uuid:pk>/anc/", views.add_anc, name="add_anc"),
    path("<uuid:pk>/delivery/", views.add_delivery, name="add_delivery"),
    path("<uuid:pk>/newborn/", views.add_newborn, name="add_newborn"),
]

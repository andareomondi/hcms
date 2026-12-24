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
    path("<uuid:pk>/report.pdf", views.after_birth_report, name="after_birth_report"),
    path("newborn/<uuid:pk>/vitals/", views.record_newborn_vitals, name="record_newborn_vitals"),
    path("labour/", views.labour_board, name="labour"),
    path("temporary-children/", views.temporary_children, name="temporary_children"),
    path("labour/admit/", views.admit_labour, name="admit_labour"),
    path("labour/<uuid:pk>/ward/", views.move_to_ward, name="move_to_ward"),
    path("newborn/<uuid:pk>/correction/", views.request_name_correction, name="request_correction"),
    path("correction/<uuid:pk>/decide/", views.decide_name_correction, name="decide_correction"),
    path("vaccine/<uuid:pk>/give/", views.give_vaccine, name="give_vaccine"),
]

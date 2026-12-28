from django.urls import path

from . import views

app_name = "wards"

urlpatterns = [
    path("", views.board, name="board"),
    path("setup/", views.setup, name="setup"),
    path("ward/save/", views.save_ward, name="save_ward"),
    path("ward/<uuid:pk>/save/", views.save_ward, name="update_ward"),
    path("ward/<uuid:pk>/bed/", views.add_bed, name="add_bed"),
    path("ward/<uuid:pk>/active/", views.toggle_ward, name="toggle_ward"),
    path("bed/<uuid:pk>/update/", views.update_bed, name="update_bed"),
    path("bed-type/save/", views.save_bed_type, name="save_bed_type"),
    path("bed-type/<uuid:pk>/save/", views.save_bed_type, name="update_bed_type"),
    path("bed/<uuid:pk>/type/", views.set_bed_type, name="set_bed_type"),
    path("bed-days/post/", views.post_bed_days, name="post_bed_days"),
    path("bed/<uuid:pk>/status/", views.bed_status, name="bed_status"),
    path("admit/<uuid:encounter_pk>/", views.admit, name="admit"),
    path("admission/<uuid:pk>/transfer/", views.transfer, name="transfer"),
    path("admission/<uuid:pk>/request-discharge/", views.request_discharge, name="request_discharge"),
    path("admission/<uuid:pk>/approve-discharge/", views.approve_discharge, name="approve_discharge"),
    path("bed/<uuid:pk>/history/", views.bed_history, name="bed_history"),
    path("occupancy/", views.occupancy, name="occupancy"),
]

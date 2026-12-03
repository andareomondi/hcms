from django.urls import path

from . import views

app_name = "clocking"

urlpatterns = [
    path("", views.clock_in_view, name="clock_in"),
    path("board/", views.board_view, name="board"),
    path("overtime.csv", views.overtime_csv, name="overtime_csv"),
    path("locations/", views.location_list, name="locations"),
    path("locations/new/", views.location_form, name="location_new"),
    path("locations/<uuid:pk>/edit/", views.location_form, name="location_edit"),
]

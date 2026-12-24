from django.urls import path

from . import views

app_name = "patients"

urlpatterns = [
    path("", views.home, name="home"),
    path("register/", views.register, name="register"),
    path("match/", views.match, name="match"),
    path("overview/", views.overview, name="overview"),
    path("manage/", views.manage, name="manage"),
    path("approvals/", views.approvals, name="approvals"),
    path("<uuid:pk>/", views.detail, name="detail"),
    path("<uuid:pk>/file/", views.patient_file, name="file"),
    path("<uuid:pk>/print/", views.print_file, name="print_file"),
    path("<uuid:pk>/relationships/add/", views.add_relationship, name="add_relationship"),
    path("<uuid:pk>/action/", views.detail_action, name="detail_action"),
    path("<uuid:pk>/national-id/reveal/", views.reveal_national_id, name="reveal_national_id"),
    path("deaths/<uuid:pk>/decide/", views.decide_death, name="decide_death"),
    path("duplicates/<uuid:pk>/resolve/", views.resolve_duplicate, name="resolve_duplicate"),
]

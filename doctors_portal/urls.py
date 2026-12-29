from django.urls import path

from . import views

app_name = "doctors_portal"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("call-next/", views.call_next, name="call_next"),
    path("consultation/<uuid:pk>/", views.consultation, name="consultation"),
    path("consultation/<uuid:pk>/note/", views.add_note, name="add_note"),
    path("consultation/<uuid:pk>/lab/", views.order_lab, name="order_lab"),
    path("consultation/<uuid:pk>/prescribe/", views.prescribe, name="prescribe"),
    path("consultation/<uuid:pk>/imaging/", views.order_imaging, name="order_imaging"),
    path("consultation/<uuid:pk>/complete/", views.complete, name="complete"),
    path("consultation/<uuid:pk>/pause/", views.pause, name="pause"),
    path("consultation/<uuid:pk>/resume/", views.resume, name="resume"),
    path("consultation/<uuid:pk>/formulary/", views.formulary_search, name="formulary_search"),
    path("consultation/<uuid:pk>/admit/", views.admit, name="admit"),
    path("scan/<uuid:pk>/cancel/", views.cancel_scan, name="cancel_scan"),
    path("note/<uuid:pk>/addendum/", views.add_addendum, name="add_addendum"),
    path("note/<uuid:pk>/pdf/", views.note_pdf, name="note_pdf"),
    path("consultation/<uuid:pk>/refer/", views.refer, name="refer"),
    path("handover/", views.handover, name="handover"),
]

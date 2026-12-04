from django.urls import path

from . import views

app_name = "billing"

urlpatterns = [
    path("encounter/<uuid:pk>/bill.pdf", views.bill_pdf_view, name="bill_pdf"),
    path("", views.desk, name="desk"),
    path("encounters/<uuid:pk>/", views.encounter_billing, name="encounter"),
    path("encounters/<uuid:pk>/action/", views.encounter_action, name="action"),
    path("payments/<uuid:pk>/receipt/", views.receipt, name="receipt"),
    path("prices/", views.prices, name="prices"),
    path("unpriced/", views.unpriced, name="unpriced"),
    path("prices/new/", views.create_price, name="create_price"),
    path("prices/<int:pk>/set/", views.set_price, name="set_price"),
]

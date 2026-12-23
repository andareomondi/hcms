from django.urls import path

from . import data_views, views

app_name = "administration"

urlpatterns = [
    path("", views.hub, name="hub"),
    path("data/", data_views.data_index, name="data_index"),
    path("data/<str:app_label>/<str:model_name>/", data_views.data_list, name="data_list"),
    path("data/<str:app_label>/<str:model_name>/new/", data_views.data_create, name="data_create"),
    path("data/<str:app_label>/<str:model_name>/<str:pk>/", data_views.data_edit, name="data_edit"),
]

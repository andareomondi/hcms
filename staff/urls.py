from django.urls import path

from . import views

app_name = "staff"

urlpatterns = [
    path("documents/<uuid:pk>/download/", views.document_download, name="document_download"),
    path("login/", views.login_view, name="login"),
    path("profile/", views.profile_view, name="profile"),
    path("logout/", views.logout_view, name="logout"),
    path("no-profile/", views.no_profile, name="no_profile"),
    path("register/", views.register_view, name="register"),
    path("register/received/", views.register_done, name="register_done"),
    path("queue/", views.queue_view, name="queue"),
    path("queue/<uuid:pk>/", views.review_view, name="review"),
    path("people/", views.staff_list, name="list"),
    path("people/<uuid:pk>/", views.staff_detail, name="detail"),
]

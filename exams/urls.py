from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("join/", views.join_exam, name="join"),
    path("exam/", views.take_exam, name="take_exam"),
    path("submit/", views.submit_exam, name="submit"),
    path("history/", views.history, name="history"),
    path("submission/<int:submission_id>/pdf/", views.submission_pdf, name="submission_pdf"),
]

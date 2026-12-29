from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("guide/", views.guide, name="guide"),
    path("join/", views.join_exam, name="join"),
    path("request-code/", views.request_exam_code, name="request_code"),
    path("exam/", views.take_exam, name="take_exam"),
    path("submit/", views.submit_exam, name="submit"),
    path("history/", views.history, name="history"),
    path("submission/<int:submission_id>/pdf/", views.submission_pdf, name="submission_pdf"),
]

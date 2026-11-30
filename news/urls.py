from django.urls import path

from . import views

app_name = "news"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("assistant/", views.news_assistant, name="assistant"),
]

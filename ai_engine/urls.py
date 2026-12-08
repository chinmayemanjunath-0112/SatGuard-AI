from django.urls import path

from . import views

app_name = "ai"
urlpatterns = [
    path("", views.ai_page, name="analysis"),
    path("assistant/", views.ai_assistant_page, name="assistant"),
    path("api/health/", views.api_health, name="api_health"),
    path("api/chat/", views.api_chat, name="api_chat"),
    path("api/chat/history/", views.api_chat_history, name="api_chat_history"),
    path("api/chat/clear/", views.api_chat_clear, name="api_chat_clear"),
    path("api/retrain/", views.api_retrain, name="api_retrain"),
]

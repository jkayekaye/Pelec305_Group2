from django.urls import path
from .views import (
    GenerateQuizView,
    QuizDetailView,
    QuizInviteDetailView,
    SubmitQuizView,
    QuizLeaderboardView,
    ShareQuizView,
    QuizHistoryView,
    PublicLibraryView,
    QuizLibraryDetailView,
    ChatroomSearchView,
)

urlpatterns = [
    path('generate/', GenerateQuizView.as_view(), name='generate-quiz'),
    path('history/', QuizHistoryView.as_view(), name='quiz-history'),
    path('library/', PublicLibraryView.as_view(), name='public-library'),
    path('library/<uuid:quiz_id>/', QuizLibraryDetailView.as_view(), name='library-quiz-detail'),
    path('invite/<str:invite_code>/', QuizInviteDetailView.as_view(), name='quiz-invite-detail'),
    path('chatrooms/search/', ChatroomSearchView.as_view(), name='chatroom-search'),
    path('<uuid:quiz_id>/', QuizDetailView.as_view(), name='quiz-detail'),
    path('<uuid:quiz_id>/submit/', SubmitQuizView.as_view(), name='submit-quiz'),
    path('<uuid:quiz_id>/leaderboard/', QuizLeaderboardView.as_view(), name='quiz-leaderboard'),
    path('<uuid:quiz_id>/share/', ShareQuizView.as_view(), name='share-quiz'),
]
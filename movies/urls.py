from django.urls import path

from . import views

urlpatterns = [
    path('', views.movie_list, name='movie_list'),
    path('thai/', views.thai_movies, name='thai_movies'),
    path('movie/<int:pk>/', views.movie_detail, name='movie_detail'),
    path('movie/<int:pk>/refetch/', views.refetch, name='refetch'),
    path('movie/<int:pk>/tmdb/', views.tmdb_lookup, name='tmdb_lookup'),
    path('movie/<int:pk>/tmdb/set/', views.tmdb_set, name='tmdb_set'),
    path('movie/<int:pk>/upload-poster/', views.upload_poster, name='upload_poster'),
    path('movie/<int:pk>/video/<int:idx>/', views.stream_video, name='stream_video'),
    path('movie/<int:pk>/video/<int:idx>/open/', views.open_video, name='open_video'),
    path('movie/<int:pk>/video/<int:idx>/sub/<int:sidx>.vtt', views.subtitle, name='subtitle'),
    path('movie/<int:pk>/video/<int:idx>/sub/<int:sidx>/delete/', views.subtitle_delete, name='subtitle_delete'),
    path('movie/<int:pk>/subtitle/upload/', views.subtitle_upload, name='subtitle_upload'),
    path('movie/<int:pk>/subcat/', views.subcat_search, name='subcat_search'),
    path('movie/<int:pk>/subcat/install/', views.subcat_install, name='subcat_install'),
    path('movie/<int:pk>/open-folder/', views.open_folder, name='open_folder'),
    path('movie/<int:pk>/delete/', views.delete_movie, name='delete_movie'),
    path('sync/', views.sync, name='sync'),
    path('downloads/', views.downloads_page, name='downloads'),
    path('downloads/status.json', views.downloads_status, name='downloads_status'),
    path('downloads/add/', views.download_add, name='download_add'),
    path('downloads/<int:pk>/<str:action>/', views.download_action, name='download_action'),
]

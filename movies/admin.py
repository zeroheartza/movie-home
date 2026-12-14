from django.contrib import admin

from .models import Download, Movie


@admin.register(Movie)
class MovieAdmin(admin.ModelAdmin):
    list_display = ['title', 'year', 'finished', 'percent', 'rating', 'poster_source', 'added_on']
    list_filter = ['finished', 'poster_source', 'hidden']
    search_fields = ['title', 'original_title', 'name', 'path']


@admin.register(Download)
class DownloadAdmin(admin.ModelAdmin):
    list_display = ['name', 'state', 'progress', 'added_at']

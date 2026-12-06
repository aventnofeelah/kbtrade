from django.apps import AppConfig


class PostsConfig(AppConfig):
    name = 'posts'

    def ready(self):
        from .files import cleanup_files
        from .models import LostFoundPost, MarketItem
        cleanup_files(MarketItem, "image")
        cleanup_files(LostFoundPost, "image")

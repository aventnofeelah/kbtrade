from django.apps import AppConfig


class UsersConfig(AppConfig):
    name = 'users'

    def ready(self):
        from posts.files import cleanup_files
        from .models import User
        cleanup_files(User, "avatar")

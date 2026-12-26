from django.apps import AppConfig


class PushConfig(AppConfig):
    name = "push"
    verbose_name = "Уведомления на телефон"

    def ready(self):
        from django.contrib.auth.signals import user_logged_out

        from .service import forget_this_device

        user_logged_out.connect(forget_this_device, dispatch_uid="push.logout")

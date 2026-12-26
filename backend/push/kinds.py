"""О чём сообщаем: заголовок и страница, куда ведёт уведомление."""

from django.utils.translation import gettext_lazy as _

KINDS = {
    "message": (_("Вам написали"), "chat:list"),
    "ride": (_("Новости об автостопе"), "hitch:mine"),
    "stay": (_("Новости о встрече с хозяином или гостем"), "hosting:requests"),
    "request": (_("Новости о заявке от туриста"), "booking:my_panel"),
    "tour_request": (_("Новости о заявке на тур"), "tours:cabinet"),
    "answer": (_("Вам ответили на заявку"), "booking:my_requests"),
}

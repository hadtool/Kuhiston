"""«Решите вместе»: друзья отмечают, куда хотят, и план пересобирается с учётом всех.

Друзьям регистрация не нужна: у них есть ссылка. О них мы знаем только имя, которое они написали.
"""

import secrets
from collections import Counter
from datetime import timedelta
from statistics import median_low

from django.conf import settings
from django.db import models
from django.http import QueryDict
from django.utils import timezone
from django.utils.http import urlencode

LIFE = timedelta(days=45)
MAX_BALLOTS = 20
WANT, SKIP = 1, -1


def new_token():
    return secrets.token_urlsafe(16)


class BoardQuerySet(models.QuerySet):
    def alive(self):
        return self.filter(expires_at__gt=timezone.now(), author__is_active=True)


class Board(models.Model):
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="boards", verbose_name="автор")
    token = models.CharField(max_length=40, unique=True, default=new_token, editable=False)
    plan_query = models.CharField(max_length=2000, editable=False)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(db_index=True)

    objects = BoardQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "общий план"
        verbose_name_plural = "общие планы"

    @property
    def params(self):
        return QueryDict(self.plan_query)

    @property
    def place_ids(self):
        return [int(pk) for pk in self.params.get("fixed", "").split(",") if pk.isdecimal()]

    def common_query(self, ballots):
        """План с учётом голосов: спорное решает большинство, остальное добирает планировщик."""
        score = Counter()
        for ballot in ballots:
            for pk, mark in ballot.marks.items():
                score[int(pk)] += mark
        places = self.place_ids
        params = self.params
        query = {key: params[key] for key in ("start", "month", "return") if key in params}
        query["days"] = median_low([ballot.days for ballot in ballots])
        query["pace"] = Counter(ballot.pace for ballot in ballots).most_common(1)[0][0]
        wanted = sorted((pk for pk in places if score[pk] > 0), key=lambda pk: -score[pk])
        unwanted = [pk for pk in places if score[pk] < 0]
        if wanted:
            query["must"] = ",".join(map(str, wanted))
        if unwanted:
            query["skip"] = ",".join(map(str, unwanted))
        return urlencode(query).replace("%2C", ",")


class Ballot(models.Model):
    board = models.ForeignKey(Board, on_delete=models.CASCADE, related_name="ballots")
    voter = models.CharField(max_length=40)  # случайная метка браузера: по ней человек меняет свой голос
    name = models.CharField(max_length=30)
    days = models.PositiveSmallIntegerField()
    pace = models.CharField(max_length=10)
    marks = models.JSONField(default=dict)  # {номер места: 1 — хочу, -1 — не хочу}
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["board", "voter"], name="one_ballot_per_browser")]

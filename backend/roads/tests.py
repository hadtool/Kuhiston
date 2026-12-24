from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from places.models import Country
from users.models import User

from .models import RoadReport, RoadSegment


class RoadTests(TestCase):
    def setUp(self):
        self.segment = RoadSegment.objects.first()  # создаёт миграция
        self.user = User.objects.create_user("driver", password="x")
        self.today = timezone.localdate()

    def report(self, **extra):
        self.client.force_login(self.user)
        return self.client.post("/roads/", {
            "segment": self.segment.pk, "status": "closed", "travelled_on": self.today.isoformat(),
            "comment": "Сошёл сель", **extra,
        })

    def test_guest_reads_but_does_not_write(self):
        self.assertContains(self.client.get("/roads/"), self.segment.name_ru)
        self.assertRedirects(self.client.post("/roads/", {}), "/users/login/?next=/roads/")

    def test_second_report_of_the_day_replaces_the_first(self):
        self.report()
        self.report(status="open", comment="Расчистили")
        self.assertEqual(RoadReport.objects.get().status, "open")
        self.assertContains(self.client.get("/roads/"), "Расчистили")

    def test_old_report_is_not_shown_as_current(self):
        RoadReport.objects.create(
            segment=self.segment, author=self.user, status="closed", travelled_on=self.today - timedelta(days=30),
        )
        self.assertNotContains(self.client.get("/roads/"), "badge road-closed")

    def test_wrong_dates_are_rejected(self):
        for days in (-1, 15):
            with self.subTest(days):
                self.report(travelled_on=(self.today - timedelta(days=days)).isoformat())
        self.assertFalse(RoadReport.objects.exists())

    def test_rude_comment_waits_for_a_moderator(self):
        self.report(comment="дурак строил")
        self.assertNotContains(self.client.get("/roads/"), "дурак строил")

    def test_button_opens_the_form_with_the_road_chosen(self):
        road = RoadSegment.objects.all()[3]
        self.assertContains(self.client.get("/roads/"), f"next=/roads/%3Froad%3D{road.pk}%23report")
        self.client.force_login(self.user)
        self.assertContains(self.client.get("/roads/", {"road": road.pk}), f'<option value="{road.pk}" selected>')
        self.assertEqual(self.client.get("/roads/", {"road": "x"}).status_code, 200)

    def test_new_edit_does_not_undo_the_moderator(self):
        self.report()
        RoadReport.objects.update(is_hidden=True)
        self.report(comment="Всё хорошо")
        self.assertTrue(RoadReport.objects.get().is_hidden)

    def test_closed_country_is_invisible(self):
        Country.objects.update(is_active=False)
        self.assertNotContains(self.client.get("/roads/"), self.segment.name_ru)

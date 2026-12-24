from datetime import timedelta
from io import BytesIO
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from booking.account import delete_account
from kuhiston.testing import LanguageTestCase, make_place
from live.models import Responder
from users.models import User

from . import service
from .models import Block, Complaint, Conversation, Message, Photo

OLD = timezone.now() - timedelta(days=30)


def picture(size=(2000, 1000)):
    """Снимок с координатами в EXIF."""
    exif = Image.Exif()
    exif[0x010F] = "SecretPhone"
    exif.get_ifd(0x8825)[1] = "N"
    buffer = BytesIO()
    Image.new("RGB", size, "green").save(buffer, "JPEG", exif=exif)
    return SimpleUploadedFile("a.jpg", buffer.getvalue(), content_type="image/jpeg")


class ChatCase(LanguageTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.asker, self.guide, self.stranger = (
            User.objects.create_user(name, f"{name}@example.com", "pass", date_joined=OLD) for name in ("asker", "guide", "stranger")
        )
        self.place = make_place("Искандеркуль", 39.07, 68.37)
        self.responder = self.answer(self.guide, self.place)
        self.client.force_login(self.asker)

    def answer(self, user, place, **extra):
        return Responder.objects.create(user=user, place=place, when="now", until=timezone.now() + timedelta(hours=3), **extra)

    def ask(self, text="Есть ли снег на перевале?"):
        return self.client.post(reverse("chat:ask", args=["place", self.responder.pk]), {"text": text})

    def talk(self):
        """Открытый разговор: вопрос и ответ."""
        self.ask()
        conversation = Conversation.objects.get()
        service.send(conversation, self.guide, "Снега нет")
        return conversation

    def write(self, conversation, **data):
        return self.client.post(reverse("chat:detail", args=[conversation.pk]), data, headers={"X-Requested-With": "fetch"})


class FirstMessageTests(ChatCase):
    def test_question_waits_for_answer(self):
        self.ask()
        conversation = Conversation.objects.get()
        self.assertFalse(conversation.is_open)
        self.assertEqual(self.write(conversation, text="Ау?").status_code, 400)
        self.assertEqual(self.write(conversation, photo=picture()).status_code, 400)
        service.send(conversation, self.guide, "Снега нет")
        self.assertEqual(self.write(conversation, text="Спасибо!").status_code, 200)
        self.assertEqual(Message.objects.count(), 3)

    def test_name_is_hidden_until_answer(self):
        self.ask()
        conversation = Conversation.objects.get()
        for url in (reverse("chat:list"), reverse("chat:detail", args=[conversation.pk]), reverse("live:map"),
                    reverse("chat:ask", args=["place", self.responder.pk])):
            self.assertNotContains(self.client.get(url, follow=True), "guide")
        service.send(conversation, self.guide, "Снега нет")
        self.assertContains(self.client.get(reverse("chat:list")), "guide")

    def test_blocked_guide_stays_nameless(self):
        self.ask()
        self.client.post(reverse("chat:block", args=[Conversation.objects.get().pk]))
        response = self.client.get(reverse("chat:list"))
        self.assertContains(response, "Заблокированные")
        self.assertNotContains(response, "guide")

    def test_no_contacts_links_or_bad_words_in_first_message(self):
        for text in ("Звони +992 90 123 45 67", "пиши @stranger_1", "https://evil.example", "a@b.ru", "это лохотрон"):
            self.assertEqual(self.ask(text).status_code, 200, text)
        self.assertFalse(Message.objects.exists())

    def test_only_those_who_agreed_can_be_asked(self):
        self.responder.until = timezone.now() - timedelta(minutes=1)
        self.responder.save()
        self.assertEqual(self.ask().status_code, 404)
        self.assertEqual(self.client.post(reverse("chat:ask", args=["user", self.guide.pk]), {"text": "Привет"}).status_code, 404)

    def test_newcomer_has_smaller_limit(self):
        User.objects.filter(pk=self.asker.pk).update(date_joined=timezone.now())
        for number in range(service.STARTS_FOR_NEWCOMER + 1):
            person = User.objects.create_user(f"p{number}", password="pass")
            self.responder = self.answer(person, self.place)
            self.ask()
        self.assertEqual(Conversation.objects.count(), service.STARTS_FOR_NEWCOMER)

    def test_two_people_have_one_conversation(self):
        conversation = self.talk()
        self.answer(self.asker, self.place)
        self.assertEqual(service.start(self.guide, self.asker, "place", "А у вас?").conversation, conversation)
        self.assertRedirects(self.client.get(reverse("chat:ask", args=["place", self.responder.pk])),
                             reverse("chat:detail", args=[conversation.pk]))


class ConversationTests(ChatCase):
    def test_stranger_sees_nothing(self):
        conversation = self.talk()
        self.write(conversation, photo=picture())
        photo = Photo.objects.get()
        self.client.force_login(self.stranger)
        for name, pk in (("detail", conversation.pk), ("feed", conversation.pk), ("photo", photo.message_id)):
            self.assertEqual(self.client.get(reverse(f"chat:{name}", args=[pk])).status_code, 404, name)
        for name in ("detail", "clear", "block", "report"):
            self.assertEqual(self.client.post(reverse(f"chat:{name}", args=[conversation.pk]), {"text": "x"}).status_code, 404, name)

    def test_photo_is_small_clean_and_private(self):
        conversation = self.talk()
        self.assertEqual(self.write(conversation, photo=picture()).status_code, 200)
        photo = Photo.objects.get()
        with Image.open(BytesIO(bytes(photo.data))) as image:
            self.assertEqual(image.size, (1280, 640))
            self.assertFalse(image.getexif())
        url = reverse("chat:photo", args=[photo.message_id])
        response = self.client.get(url)
        self.assertEqual((response.status_code, response["Content-Type"]), (200, "image/jpeg"))
        self.assertEqual(response["Cache-Control"], "private, no-cache")
        self.assertEqual(self.client.get(url, headers={"If-None-Match": response["ETag"]}).status_code, 304)
        Message.objects.filter(pk=photo.message_id).update(expires_at=timezone.now())
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_not_a_photo_is_refused(self):
        conversation = self.talk()
        fake = SimpleUploadedFile("a.jpg", b"<script>", content_type="image/jpeg")
        self.assertEqual(self.write(conversation, photo=fake).status_code, 400)

    def test_photo_budget(self):
        conversation = self.talk()
        with mock.patch.object(service, "PHOTO_BUDGET", 0):
            self.assertEqual(self.write(conversation, photo=picture()).status_code, 400)
        self.assertEqual(self.write(conversation, text="Словами").status_code, 200)

    def test_repeat_on_bad_connection_is_one_message(self):
        conversation = self.talk()
        for _attempt in range(2):
            self.write(conversation, text="Еду", nonce="abc")
        self.assertEqual(Message.objects.filter(text="Еду").count(), 1)

    def test_feed_brings_only_news_and_marks_read(self):
        conversation = self.talk()
        self.assertContains(self.client.get(reverse("live:map")), 'class="count"')
        first = self.client.get(reverse("chat:feed", args=[conversation.pk])).json()
        self.assertIn("Снега нет", first["html"])
        self.assertNotContains(self.client.get(reverse("live:map")), 'class="count"')
        service.send(conversation, self.guide, "<b>Дождь</b>")
        second = self.client.get(reverse("chat:feed", args=[conversation.pk]), {"after": first["last"]}).json()
        self.assertNotIn("Снега нет", second["html"])
        self.assertIn("&lt;b&gt;Дождь", second["html"])

    def test_point_disappears_after_three_hours(self):
        conversation = self.talk()
        self.assertEqual(self.write(conversation, point="nan,1").status_code, 400)
        self.assertEqual(self.write(conversation, point="39.071234,68.371234").status_code, 200)
        point = Message.objects.get(latitude__isnull=False)
        self.assertLessEqual(point.expires_at - point.created_at, timedelta(hours=3))
        self.assertContains(self.client.get(reverse("chat:detail", args=[conversation.pk])), "39.071234")
        Message.objects.filter(pk=point.pk).update(expires_at=timezone.now())
        self.assertNotContains(self.client.get(reverse("chat:detail", args=[conversation.pk])), "39.071234")
        service.clean_up()
        self.assertFalse(Message.objects.filter(pk=point.pk).exists())

    def test_block_works_both_ways(self):
        conversation = self.talk()
        self.client.post(reverse("chat:block", args=[conversation.pk]))
        with self.assertRaises(service.Refused):
            service.send(conversation, self.guide, "Почему?")
        self.assertEqual(self.write(conversation, text="Привет").status_code, 400)
        self.assertNotContains(self.client.get(reverse("live:map")), 'id="responders"')
        self.client.post(reverse("chat:unblock", args=[Block.objects.get().pk]))
        self.assertEqual(self.write(conversation, text="Привет").status_code, 200)

    def test_block_takes_back_photos_and_points(self):
        conversation = self.talk()
        self.write(conversation, photo=picture((50, 50)))
        self.write(conversation, point="39.07,68.37")
        service.send(conversation, self.guide, "", photo=picture((50, 50)))
        self.client.post(reverse("chat:block", args=[conversation.pk]))
        self.assertEqual([photo.message.author for photo in Photo.objects.all()], [self.guide])
        self.assertFalse(Message.objects.filter(latitude__isnull=False).exists())

    def test_second_complaint_is_not_stored(self):
        conversation = self.talk()
        for _attempt in range(2):
            self.client.post(reverse("chat:report", args=[conversation.pk]))
        self.assertEqual(Complaint.objects.count(), 1)

    def test_long_absence_does_not_lose_messages(self):
        conversation = self.talk()
        url, last = reverse("chat:feed", args=[conversation.pk]), Message.objects.latest("pk").pk
        later = timezone.now() + timedelta(days=1)
        Message.objects.bulk_create([
            Message(conversation=conversation, author=self.guide, text=f"№{n}.", expires_at=later) for n in range(150)
        ])
        html = ""
        for _poll in range(2):
            data = self.client.get(url, {"after": last}).json()
            html, last = html + data["html"], data["last"]
        self.assertTrue(all(f"№{n}." in html for n in range(150)))

    def test_complaint_keeps_a_fragment_and_blocks(self):
        conversation = self.talk()
        service.send(conversation, self.guide, "", photo=picture((50, 50)))
        self.client.post(reverse("chat:report", args=[conversation.pk]), {"reason": "Грубит"})
        complaint = Complaint.objects.get()
        self.assertIn("Снега нет", complaint.evidence)
        self.assertTrue(complaint.photo)
        self.assertTrue(Block.objects.filter(who=self.asker, whom=self.guide).exists())
        delete_account(self.guide, lambda name, language: "")
        complaint.refresh_from_db()
        self.assertEqual((complaint.about, complaint.about_name), (None, "guide"))
        self.assertFalse(Conversation.objects.exists())

    def test_admin_opens_complaint(self):
        service.complain(self.asker, self.guide, "x", self.talk())
        self.client.force_login(User.objects.create_superuser("root", password="pass"))
        complaint = Complaint.objects.get()
        self.assertContains(self.client.get(reverse("admin:chat_complaint_change", args=[complaint.pk])), "Снега нет")
        self.assertContains(self.client.get(reverse("admin:chat_complaint_changelist")), "guide")

    def test_three_complaints_stop_new_conversations(self):
        for number in range(service.COMPLAINTS_TO_MUTE):
            service.complain(User.objects.create_user(f"c{number}", password="pass"), self.asker, "спам")
        self.ask()
        self.assertFalse(Conversation.objects.exists())

    def test_clear_hides_for_one_and_deletes_for_both(self):
        conversation = self.talk()
        url = reverse("chat:clear", args=[conversation.pk])
        self.client.post(url)
        self.assertNotContains(self.client.get(reverse("chat:list")), "Снега нет")
        self.assertEqual(Message.objects.count(), 2)
        self.client.force_login(self.guide)
        self.client.post(url)
        self.assertFalse(Message.objects.exists())

    @override_settings(EMAIL_READY=True)
    def test_one_letter_until_read(self):
        conversation = self.talk()
        self.assertEqual([letter.to for letter in mail.outbox], [["guide@example.com"]])
        for _attempt in range(2):
            self.write(conversation, text="Тайный текст")
        self.assertEqual(len(mail.outbox), 1)
        self.client.force_login(self.guide)
        self.client.get(reverse("chat:detail", args=[conversation.pk]))
        self.client.force_login(self.asker)
        self.write(conversation, text="Ещё")  # разговор у собеседника открыт прямо сейчас
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn("Тайный", mail.outbox[0].body)

    def test_old_conversations_are_deleted(self):
        conversation = self.talk()
        Conversation.objects.filter(pk=conversation.pk).update(updated_at=OLD - timedelta(days=1))
        self.client.get(reverse("chat:list"))
        self.assertFalse(Conversation.objects.exists())


class ResponderTests(ChatCase):
    def test_turn_on_and_off(self):
        url = reverse("live:answer")
        data = {"place": self.place.pk, "when": "now", "note": "Пришлю фото", "hours": 3}
        self.assertRedirects(self.client.post(url, data), reverse("live:map"))
        self.assertLess(self.asker.responder.until, timezone.now() + timedelta(hours=4))
        self.assertEqual(self.client.post(url, data | {"note": "Мой телефон 900 12 34 56"}).status_code, 200)
        self.client.post(reverse("live:answer_stop"))
        self.assertFalse(Responder.objects.filter(user=self.asker).exists())

    def test_pamir_and_border_show_only_region(self):
        pamir = make_place("Каракуль", 39.0, 73.5, region="gbao")
        border = make_place("Пяндж", 37.2, 69.1, region="khatlon")
        self.responder.delete()
        for place in (pamir, border):
            self.responder = self.answer(self.guide, place)
            self.assertTrue(place.near_border or place.region.needs_permit)
            for page in (reverse("live:map"), reverse("live:map") + f"?about={place.pk}", reverse("chat:ask", args=["place", self.responder.pk])):
                content = self.client.get(page).content.decode().split('id="me"')[0]
                self.assertNotIn(place.name_ru, content)
            self.assertNotContains(self.client.get(reverse("live:map")), "сейчас там")
            self.assertNotContains(self.client.get(place.get_absolute_url()), "Спросить того, кто там")
            self.ask()
            self.assertIsNone(Conversation.objects.get().place)
            Conversation.objects.all().delete()
            self.responder.delete()

    def test_place_page_leads_to_people(self):
        self.assertContains(self.client.get(self.place.get_absolute_url()), f"about={self.place.pk}#ask")

    def test_guest_sees_only_a_number(self):
        self.client.logout()
        content = self.client.get(reverse("live:map")).content.decode()
        self.assertIn("Готовы ответить сейчас:", content)
        self.assertNotIn("live-askable", content)
        self.assertNotIn(reverse("chat:ask", args=["place", self.responder.pk]), content)

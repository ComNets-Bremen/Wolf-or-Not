import re
import tempfile
from datetime import timedelta
from io import BytesIO, StringIO
from pathlib import Path
from unittest import mock, skipUnless
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from PIL import Image as PI

from . import sources
from .models import ApiKey, ApiKeyAccess, Class, Dataset, FailedLogin, Image, Poll, Property


def image_bytes(size=(60, 40), kind="JPEG"):
    out = BytesIO()
    PI.new("RGB", size, "red").save(out, kind)
    return out.getvalue()


def upload_file(name="wolf.jpg", content=None):
    return SimpleUploadedFile(name, image_bytes() if content is None else content)


def post_form(client, url, data, **extra):
    """
    Like a browser. The test client uses multipart, which is refused for anonymous users
    """
    return client.post(url, urlencode(data, doseq=True),
                       content_type="application/x-www-form-urlencoded", **extra)


class BaseTest(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        overrides = override_settings(
            MEDIA_ROOT=folder.name, SOURCE_KEY_FILE=str(self.folder / "source.key"),
            ALLOWED_HOSTS=["testserver"],
            STORAGES={"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
                      "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}})
        overrides.enable()
        self.addCleanup(overrides.disable)
        sources._key.cache_clear()
        self.addCleanup(sources._key.cache_clear)

        self.active = Dataset.objects.create(dataset_name="active")
        self.inactive = Dataset.objects.create(dataset_name="inactive", dataset_active=False)
        self.wolf = Class.objects.create(class_name="Wolf", class_id=1)
        self.hidden = Class.objects.create(class_name="Hidden", class_id=2, class_is_visible=False)
        self.user = User.objects.create_user("user", password="secret")

    def add_image(self, dataset=None, name="wolf.jpg"):
        return Image.objects.create(image=upload_file(name), image_dataset=dataset or self.active)

    def add_key(self, name="new", rights=None, **fields):
        """
        rights: {dataset: "read write delete"}
        """
        key = ApiKey(api_key_name=name, **fields)
        secret = key.set_new_key()
        key.save()
        for dataset, names in (rights or {}).items():
            ApiKeyAccess.objects.create(api_key=key, dataset=dataset,
                                        **{f"can_{r}": True for r in names.split()})
        return key, secret

    def allow(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))

    def stored_files(self):
        return sorted(p.name for p in self.folder.glob("images/**/*") if p.is_file())


class UploadTest(BaseTest):
    def setUp(self):
        super().setUp()
        self.allow("upload_images")
        self.client.force_login(self.user)

    def upload(self, *files):
        return self.client.post(reverse("upload_images"),
                                {"image_dataset": self.active.pk, "image": list(files)})

    def test_multiple_images(self):
        response = self.upload(upload_file("a.jpg"), upload_file("b.png", image_bytes(kind="PNG")))
        self.assertRedirects(response, reverse("upload_images"))
        self.assertEqual(sorted(Image.objects.values_list("image_original_name", flat=True)),
                         ["a.jpg", "b.png"])
        self.assertEqual(self.stored_files(), ["a.jpg", "b.png"])

    def test_every_file_is_checked(self):
        for bad in (b"<script></script>", b"", image_bytes((900, 900))[:700]):
            for files in ((bad, None), (None, bad)):
                with self.subTest(bad=bad[:10], files=files):
                    response = self.upload(*(upload_file(f"{i}.jpg", f) for i, f in enumerate(files)))
                    self.assertEqual(response.status_code, 200)
                    self.assertContains(response, "errorlist")
        self.assertFalse(Image.objects.exists())
        self.assertEqual(self.stored_files(), [])

    def test_extension_fits_to_content(self):
        self.upload(upload_file("evil.html"))
        self.assertEqual(self.stored_files(), ["evil.jpg"])
        self.assertEqual(Image.objects.get().image_original_name, "evil.html")

    def test_other_formats(self):
        self.assertContains(self.upload(upload_file("a.gif", image_bytes(kind="GIF"))), "not a valid")

    @override_settings(MAX_IMAGE_PIXELS=1000)
    def test_too_many_pixels(self):
        self.assertContains(self.upload(upload_file()), "megapixels")

    @override_settings(MAX_IMAGE_BYTES=100)
    def test_file_too_large(self):
        self.assertContains(self.upload(upload_file()), "larger than")

    @override_settings(MAX_REQUEST_BYTES=100)
    def test_request_too_large(self):
        self.assertEqual(self.upload(upload_file()).status_code, 413)

    def test_default_limit(self):
        self.assertContains(self.client.get(reverse("upload_images")), "Maximum size per image: 10 MB")
        # Decoders ignore data after the end of an image
        content = image_bytes()
        for size, stored in ((10 * 2**20, 1), (10 * 2**20 + 1, 1)):
            self.upload(upload_file(content=content.ljust(size, b"x")))
            self.assertEqual(Image.objects.count(), stored)

    def test_no_file(self):
        self.assertContains(self.upload(), "required")

    def test_permission(self):
        self.user.user_permissions.clear()
        self.assertEqual(self.upload(upload_file()).status_code, 403)
        self.assertFalse(Image.objects.exists())

    def test_anonymous_body_is_not_read(self):
        client = Client(enforce_csrf_checks=True)
        client.get(reverse("login"))
        with mock.patch("django.http.request.HttpRequest._load_post_and_files") as load:
            response = client.post(reverse("upload_images"), {"image": upload_file()})
        self.assertEqual(response.status_code, 403)
        load.assert_not_called()


class ImageTest(BaseTest):
    def original_size(self, image, **headers):
        response = self.client.get(image.get_original_image_url(), **headers)
        self.assertEqual(response.status_code, 200)
        return PI.open(BytesIO(response.getvalue())).size

    def test_inactive_dataset(self):
        image = self.add_image(self.inactive)
        for url in (image.get_image_url(), image.get_original_image_url()):
            self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(image.get_image_url()).status_code, 200)

    def test_broken_and_large_files(self):
        image = self.add_image()
        with override_settings(MAX_IMAGE_PIXELS=1000):
            self.assertEqual(self.client.get(image.get_image_url()).status_code, 404)
        Path(image.image.path).write_bytes(b"broken")
        self.assertEqual(self.client.get(image.get_image_url()).status_code, 404)

    def test_key(self):
        image = self.add_image(self.inactive)
        key, secret = self.add_key(api_key_legacy=True)
        header = {"HTTP_AUTHORIZATION": f"Token {secret}"}
        self.assertEqual(self.original_size(image, **header), (60, 40))
        key.refresh_from_db()
        self.assertIsNotNone(key.api_key_last_used)
        self.assertNotIn(secret, str(ApiKey.objects.values()))

        url = image.get_original_image_url()
        for change in ({"api_key_active": False},
                       {"api_key_active": True, "api_key_expires": timezone.now()}):
            ApiKey.objects.update(**change)
            self.assertEqual(self.client.get(url, **header).status_code, 401)
        for wrong in ("Token x", "Token", "Bearer " + secret, "Token " + key.api_key_hash):
            self.assertEqual(self.client.get(url, HTTP_AUTHORIZATION=wrong).status_code, 401)


class PollTest(BaseTest):
    url = "/simplelabel/poll"

    def ticket(self, client=None):
        html = (client or self.client).get(self.url).content.decode()
        found = re.search(r'name="ticket" value="([^"]+)"', html)
        return found and found[1]

    def vote(self, client=None, ticket=None, button="submit_1", **extra):
        client = client or self.client
        data = {"ticket": ticket or self.ticket(client), button: "x"}
        return post_form(client, self.url, data, **extra)

    def test_vote(self):
        image, prop = self.add_image(), Property.objects.create(property_name="Hard to see")
        response = post_form(self.client, self.url, {
            "ticket": self.ticket(), "submit_1": "Wolf", "properties": [prop.pk]},
            HTTP_X_FORWARDED_FOR="1.2.3.4")
        self.assertRedirects(response, self.url)
        poll = Poll.objects.get()
        self.assertEqual((poll.poll_image, poll.poll_class.get(), poll.poll_property.get(), poll.poll_ip),
                         (image, self.wolf, prop, "1.2.3.4"))

    def test_one_vote_per_session(self):
        self.add_image()
        ticket = self.ticket()
        for _ in range(3):
            self.assertEqual(self.vote(ticket=ticket).status_code, 302)
        self.assertEqual(Poll.objects.count(), 1)
        self.assertContains(self.client.get(self.url), "No more images")
        self.vote(Client())
        self.assertEqual(Poll.objects.count(), 2)

    def test_ticket_is_required(self):
        self.add_image()
        other = self.ticket(Client())
        self.client.get(self.url)
        for ticket in ("x", other):
            self.assertContains(self.vote(ticket=ticket), "not counted")
        post_form(self.client, self.url, {"submit_1": "x"})
        ticket = self.ticket()
        with override_settings(POLL_TICKET_SECONDS=-1):
            self.assertContains(self.vote(ticket=ticket), "not counted")
        self.assertFalse(Poll.objects.exists())

    def test_invalid_buttons(self):
        self.add_image()
        for button in ("submit_2", "submit_77", "submit_a", "submit_", "other"):
            self.assertEqual(self.vote(button=button).status_code, 400)
        self.assertFalse(Poll.objects.exists())

    def test_dataset_was_deactivated(self):
        self.add_image()
        ticket = self.ticket()
        Dataset.objects.update(dataset_active=False)
        self.assertEqual(self.vote(ticket=ticket).status_code, 200)
        self.assertFalse(Poll.objects.exists())

    def test_max_polls(self):
        Dataset.objects.update(dataset_max_polls=1)
        self.add_image()
        clients = [Client(), Client()]
        tickets = [self.ticket(c) for c in clients]
        for client, ticket in zip(clients, tickets):
            self.assertEqual(self.vote(client, ticket).status_code, 302)
        self.assertEqual(Poll.objects.count(), 1)

    @override_settings(POLL_LIMIT_COUNT=2)
    def test_limit_per_address(self):
        self.add_image()
        def status(ip):
            return self.vote(Client(), HTTP_X_FORWARDED_FOR=ip).status_code
        self.assertEqual([status("1.1.1.1") for _ in range(3)], [302, 302, 429])
        # Entries of the client in front of the one of the proxy do not help
        self.assertEqual(status("9.9.9.9, 1.1.1.1"), 429)
        self.assertEqual(status("2.2.2.2"), 302)
        self.assertEqual([status(f"2001:db8::{i}") for i in range(3)], [302, 302, 429])
        self.assertEqual(status("2001:db8:0:1::1"), 302)
        Poll.objects.update(poll_date=timezone.now() - timedelta(hours=1))
        self.assertEqual(status("1.1.1.1"), 302)

    @override_settings(POLL_USE_BETAVARIATE=False)
    def test_uniform_selection(self):
        self.add_image()
        self.vote()
        self.assertEqual(Poll.objects.count(), 1)

    def test_client_ip(self):
        def ip(count, **meta):
            with override_settings(TRUSTED_PROXY_COUNT=count):
                return sources.client_ip(RequestFactory().get("/", **meta))
        forwarded = {"HTTP_X_FORWARDED_FOR": "1.1.1.1, 2.2.2.2", "REMOTE_ADDR": "3.3.3.3"}
        self.assertEqual([ip(n, **forwarded) for n in (0, 1, 2, 3)],
                         ["3.3.3.3", "2.2.2.2", "1.1.1.1", "3.3.3.3"])
        self.assertEqual(ip(1, HTTP_X_FORWARDED_FOR="<b>", REMOTE_ADDR="::ffff:3.3.3.3"), "3.3.3.3")

    def test_cleanup(self):
        for _ in range(2):
            self.add_image()
            self.vote(HTTP_X_FORWARDED_FOR="1.1.1.1")
        old = Poll.objects.first()
        Poll.objects.filter(pk=old.pk).update(poll_date=timezone.now() - timedelta(days=31))
        call_command("cleanup", stdout=StringIO())
        self.assertEqual(Poll.objects.filter(poll_ip=None).get(), old)
        self.assertEqual(Poll.objects.values("poll_source").distinct().count(), 1)


class DownloadTest(BaseTest):
    url = "/simplelabel/download"

    def test_permission(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_download(self):
        self.allow("export_results")
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        image = self.add_image()
        for cls in (self.wolf, self.hidden):
            Poll.objects.create(poll_image=image).poll_class.add(cls)
        self.hidden.delete()
        response = self.client.post(self.url, {"datasets": self.active.pk, "num_polls": "0"})
        entry, = response.json()["images"]
        self.assertEqual(entry["image_original_name"], "wolf.jpg")
        self.assertEqual([p["class"] for p in entry["polls"]], ["Wolf"])
        self.assertEqual(entry["relative_class_voting"], {"1": 1.0})


class AdminTest(BaseTest):
    def setUp(self):
        super().setUp()
        self.client.force_login(User.objects.create_superuser("admin", password="secret"))

    def test_new_key(self):
        response = self.client.post("/admin/simplelabel/apikey/add/", {
            "api_key_name": "test", "api_key_active": "on",
            "apikeyaccess_set-TOTAL_FORMS": 1, "apikeyaccess_set-INITIAL_FORMS": 0,
            "apikeyaccess_set-0-dataset": self.active.pk, "apikeyaccess_set-0-can_write": "on"}, follow=True)
        key = re.search(r"won_[\w-]{43}", response.content.decode())[0]
        found = ApiKey.find(key)
        self.assertEqual(found.api_key_name, "test")
        self.assertEqual((found.rights(self.active), found.rights(self.inactive)), ({"write"}, set()))
        self.client.post(f"/admin/simplelabel/apikey/{found.pk}/change/", {
            "api_key_name": "renamed", "api_key_active": "on",
            "apikeyaccess_set-TOTAL_FORMS": 0, "apikeyaccess_set-INITIAL_FORMS": 0})
        self.assertEqual(ApiKey.find(key).api_key_name, "renamed")

    def test_delete_related_votes(self):
        images = [self.add_image() for _ in range(3)]
        def add(image, ip, session):
            return Poll.objects.create(poll_image=image, poll_ip=None, poll_session=session,
                                       poll_source=sources.source_hash(ip))
        bad = [add(images[0], "1.1.1.1", "a"), add(images[1], "1.1.1.1", "a"), add(images[2], "1.1.1.1", "b")]
        good = add(images[0], "2.2.2.2", "c")
        old = Poll.objects.create(poll_image=images[0])
        url = "/admin/simplelabel/poll/"
        self.assertContains(self.client.get(url, {"q": "1.1.1.1"}), "3 polls")

        data = {"action": "delete_same_session", "_selected_action": [bad[0].pk]}
        self.assertContains(self.client.post(url, data), "2 votes")
        self.assertEqual(Poll.objects.count(), 5)
        self.client.post(url, {**data, "confirm": "yes"})
        self.assertEqual(Poll.objects.count(), 3)
        # Votes without this information must not count as one group
        self.client.post(url, {**data, "_selected_action": [old.pk], "confirm": "yes"})
        self.assertEqual(Poll.objects.count(), 3)
        self.client.post(url, {"action": "delete_same_source", "_selected_action": [bad[2].pk], "confirm": "yes"})
        self.assertCountEqual(Poll.objects.all(), [good, old])


class LoginTest(BaseTest):
    @override_settings(LOGIN_LIMIT_COUNT=3)
    def test_limit(self):
        def login(password, ip="1.1.1.1", url="/accounts/login/"):
            client = Client()
            post_form(client, url, {"username": "user", "password": password}, HTTP_X_FORWARDED_FOR=ip)
            return "sessionid" in client.cookies
        self.assertTrue(login("secret"))
        for _ in range(5):
            self.assertFalse(login("wrong"))
        self.assertEqual(FailedLogin.objects.count(), 3)
        self.assertFalse(login("secret"))
        self.assertFalse(login("secret", url="/admin/login/"))
        self.assertTrue(login("secret", ip="2.2.2.2"))
        FailedLogin.objects.update(date=timezone.now() - timedelta(hours=1))
        self.assertTrue(login("secret"))

    @skipUnless(settings.SECURE_COOKIES, "Disabled for local tests without HTTPS")
    def test_headers(self):
        response = self.client.get("/accounts/login/", secure=True)
        self.assertIn("default-src 'self'", response["Content-Security-Policy"])
        self.assertTrue(settings.SESSION_COOKIE_SECURE and response.cookies["csrftoken"]["secure"])
        self.assertIn("Strict-Transport-Security", response)

    def test_private_host(self):
        self.assertEqual(self.client.get("/simplelabel/", HTTP_HOST="10.1.2.3").status_code, 400)


class ApiTest(BaseTest):
    def call(self, secret, path, method="get", **data):
        return getattr(self.client, method)("/api/v1/" + path, data,
                                            HTTP_AUTHORIZATION=f"Token {secret}")

    def upload(self, secret, external_id="a", file=None, dataset=None):
        return self.call(secret, f"datasets/{(dataset or self.active).pk}/images", "post",
                         external_id=external_id, image=file or upload_file())

    def test_authentication(self):
        for header in ({}, {"HTTP_AUTHORIZATION": "Token x"}, {"HTTP_AUTHORIZATION": "x"}):
            response = self.client.get("/api/v1/datasets", **header)
            self.assertEqual((response.status_code, "error" in response.json()), (401, True))
        # A login does not help, as there is no CSRF protection
        self.client.force_login(User.objects.create_superuser("admin"))
        self.assertEqual(self.client.get("/api/v1/images").status_code, 401)
        self.assertEqual(self.call(self.add_key(api_key_legacy=True)[1], "datasets").status_code, 403)

    def test_body_is_read_after_the_checks(self):
        _, reader = self.add_key(rights={self.active: "read"})
        with mock.patch("django.http.request.HttpRequest._load_post_and_files") as load:
            self.assertEqual([self.upload("x").status_code, self.upload(reader).status_code], [401, 403])
            _, writer = self.add_key("writer", {self.active: "write"})
            with override_settings(MAX_IMAGE_BYTES=-2**16):
                self.assertEqual(self.upload(writer).status_code, 413)
        load.assert_not_called()

    def test_datasets(self):
        _, one = self.add_key("one", {self.inactive: "read write"})
        _, every = self.add_key("all", {self.active: "delete"}, api_key_read_all=True)
        def rights(secret):
            return {d["name"]: d["rights"] for d in self.call(secret, "datasets").json()["datasets"]}
        self.assertEqual(rights(one), {"inactive": ["read", "write"]})
        self.assertEqual(rights(every), {"active": ["delete", "read"], "inactive": ["read"]})
        Dataset.objects.create(dataset_name="later")
        self.assertIn("later", rights(every))

    def test_upload(self):
        _, secret = self.add_key(rights={self.active: "write"})
        response = self.upload(secret, "crop-1", upload_file("evil.html"))
        self.assertEqual(response.status_code, 201)
        image = Image.objects.get()
        self.assertEqual(response.json(), {"image_uuid": str(image.pk), "external_id": "crop-1"})
        self.assertEqual((image.image_dataset, image.image_original_name), (self.active, "evil.html"))

        again = self.upload(secret, "crop-1")
        self.assertEqual((again.status_code, again.json()), (200, response.json()))
        other = self.upload(secret, "crop-1", upload_file(content=image_bytes((10, 10))))
        self.assertEqual(other.status_code, 409)
        self.assertEqual(self.upload(secret, "crop-2").status_code, 201)
        self.assertEqual(self.stored_files(), ["evil.jpg", "wolf.jpg"])

    def test_simultaneous_upload(self):
        _, secret = self.add_key(rights={self.active: "write"})
        self.upload(secret)
        first = Image.objects.get()
        with mock.patch("simplelabel.api.Image.objects.filter") as found:
            found.return_value.first.side_effect = [None, first]
            self.assertEqual(self.upload(secret).status_code, 200)
        self.assertEqual((Image.objects.count(), self.stored_files()), (1, ["wolf.jpg"]))

    def test_invalid_uploads(self):
        _, secret = self.add_key(rights={self.active: "write"})
        for external_id, file in (("", None), ("a" * 101, None), ("a\n", None),
                                  ("a", upload_file(content=b"x")),
                                  ("a", [upload_file(), upload_file()])):
            self.assertEqual(self.upload(secret, external_id, file).status_code, 400)
        path = f"/api/v1/datasets/{self.active.pk}/images"
        header = {"HTTP_AUTHORIZATION": f"Token {secret}"}
        self.assertEqual(self.client.post(path, {}, "application/json", **header).status_code, 415)
        self.assertEqual(self.client.get(path, **header).status_code, 405)
        self.assertEqual(self.stored_files(), [])

    def test_rights(self):
        image, foreign = self.add_image(), self.add_image(self.inactive)
        def status(secret, img):
            return [self.upload(secret, str(img.pk), dataset=img.image_dataset).status_code,
                    self.call(secret, f"images/{img.pk}/original").status_code,
                    self.call(secret, "images", dataset=img.image_dataset.pk).status_code,
                    self.call(secret, f"images/{img.pk}", "delete").status_code]
        _, read = self.add_key("read", {self.active: "read"})
        self.assertEqual(status(read, image), [403, 200, 200, 403])
        _, write = self.add_key("write", {self.active: "write"})
        self.assertEqual(status(write, image), [201, 404, 404, 404])
        _, every = self.add_key("all", api_key_read_all=True)
        self.assertEqual(status(every, foreign), [403, 200, 200, 403])
        _, delete = self.add_key("delete", {self.active: "delete"})
        self.assertEqual(status(delete, foreign), [404] * 4)
        self.assertEqual(status(delete, image), [404, 404, 404, 204])
        self.assertFalse(Image.objects.filter(pk=image.pk).exists())
        self.assertFalse(Path(image.image.path).exists())

        # The address of the web page follows the same rules
        for secret, expected in ((every, 200), (read, 404)):
            response = self.client.get(foreign.get_original_image_url(),
                                       HTTP_AUTHORIZATION=f"Token {secret}")
            self.assertEqual(response.status_code, expected)

    def test_images(self):
        _, secret = self.add_key(rights={self.active: "read"})
        added = [self.add_image(name=f"{i}.jpg") for i in range(5)]
        self.add_image(self.inactive)
        poll = Poll.objects.create(poll_image=added[0])
        poll.poll_class.add(self.wolf)
        poll.poll_property.add(Property.objects.create(property_name="Unsure"))

        names, cursor, pages = [], "", 0
        while cursor is not None:
            result = self.call(secret, "images", limit=2, cursor=cursor).json()
            names += [i["image_original_name"] for i in result["images"]]
            cursor, pages = result["next_cursor"], pages + 1
        self.assertEqual((sorted(names), pages), ([f"{i}.jpg" for i in range(5)], 3))
        self.assertEqual(len(result["classes"]), 2)

        entry, = self.call(secret, "images", min_polls=1).json()["images"]
        self.assertEqual(entry["polls"], [{"class": "Wolf", "class_id": 1, "properties": ["Unsure"]}])
        for wrong in ({"limit": 0}, {"limit": 501}, {"min_polls": "x"}, {"cursor": "x"}):
            self.assertEqual(self.call(secret, "images", **wrong).status_code, 400)
        self.assertEqual(self.call(secret, "images", dataset=self.inactive.pk).status_code, 404)
        with self.assertNumQueries(7):
            self.call(secret, "images")

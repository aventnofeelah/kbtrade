from django.contrib.auth import get_user_model
from django.test import TestCase


class AccountTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("student@kbtu.kz", "test-password-381", first_name="Student")

    def test_profile_requires_login(self):
        self.assertEqual(self.client.get("/profile/").status_code, 302)

    def test_profile_updates_name_but_not_verified_email(self):
        self.client.force_login(self.user)
        response = self.client.post("/profile/", {"first_name": "Aruzhan", "last_name": "Test", "email": "other@example.com"})
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Aruzhan")
        self.assertEqual(self.user.email, "student@kbtu.kz")

    def test_login_and_authenticated_registration_redirect(self):
        response = self.client.post("/login/", {"username": self.user.email, "password": "test-password-381"})
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(self.client.get("/register/"), "/home/")

    def test_account_pages_render(self):
        self.client.force_login(self.user)
        for path in ("/profile/", "/profile/listings/", "/profile/password/"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, self.user.email)

    def test_profile_avatar_upload(self):
        import tempfile
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        image = BytesIO()
        Image.new("RGB", (20, 20), "green").save(image, format="PNG")
        self.client.force_login(self.user)
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            response = self.client.post("/profile/", {
                "first_name": "Student", "last_name": "Test",
                "avatar": SimpleUploadedFile("avatar.png", image.getvalue(), content_type="image/png")})
            self.assertEqual(response.status_code, 302)
            self.user.refresh_from_db()
            self.assertTrue(self.user.avatar.storage.exists(self.user.avatar.name))

    def test_registration_verification_redirects_and_creates_account(self):
        from django.core import mail
        import re
        response = self.client.post("/register/", {"email": "new@kbtu.kz"})
        self.assertRedirects(response, "/register/verify/")
        self.assertFalse(get_user_model().objects.filter(email="new@kbtu.kz").exists())
        code = re.search(r"\d{6}", mail.outbox[0].body).group()
        response = self.client.post("/register/verify/", {
            "code": code, "first_name": "New", "last_name": "Student",
            "password1": "New-strong-test-password-762!", "password2": "New-strong-test-password-762!"})
        self.assertRedirects(response, "/home/")
        self.assertTrue(get_user_model().objects.filter(email="new@kbtu.kz").exists())

    def test_password_change_keeps_account_signed_in(self):
        self.client.force_login(self.user)
        response = self.client.post("/profile/password/", {
            "old_password": "test-password-381", "new_password1": "Other-strong-password-762!",
            "new_password2": "Other-strong-password-762!"})
        self.assertRedirects(response, "/profile/password/done/")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Other-strong-password-762!"))
        self.assertEqual(self.client.get("/profile/").status_code, 200)


class SessionSecurityTests(TestCase):
    """T26: sign-out and expired sessions must block access to private pages and actions."""

    PRIVATE_PAGES = ("/profile/", "/profile/listings/", "/profile/password/", "/listings/new/")

    def setUp(self):
        from posts.models import Category, MarketItem
        self.user = get_user_model().objects.create_user("student@kbtu.kz", "test-password-381")
        category = Category.objects.create(name="Test lamps", section="market")
        self.item = MarketItem.objects.create(author=self.user, title="Private lamp", description="Lamp",
                                              category=category, price=1000, condition="used")
        self.item_url = f"/listings/market/{self.item.pk}"

    def login(self):
        response = self.client.post("/login/", {"username": self.user.email, "password": "test-password-381"})
        self.assertEqual(response.status_code, 302)

    def expire_session(self):
        from datetime import timedelta
        from django.contrib.sessions.models import Session
        from django.utils import timezone
        Session.objects.filter(pk=self.client.session.session_key).update(
            expire_date=timezone.now() - timedelta(seconds=1))

    def assert_blocked(self):
        for path in self.PRIVATE_PAGES:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertTrue(response["Location"].startswith("/login/?next="), path)
        # Owner-only actions must not run without a valid session.
        self.client.post(f"{self.item_url}/edit/", {"title": "Hacked"})
        self.client.post(f"{self.item_url}/delete/")
        self.item.refresh_from_db()
        self.assertEqual(self.item.title, "Private lamp")

    def test_logout_requires_post(self):
        self.login()
        self.assertEqual(self.client.get("/logout/").status_code, 405)
        self.assertEqual(self.client.get("/profile/").status_code, 200)

    def test_sign_out_blocks_private_pages_and_actions(self):
        self.login()
        response = self.client.post("/logout/")
        self.assertEqual(response.status_code, 302)
        self.assert_blocked()

    def test_old_session_cookie_is_useless_after_sign_out(self):
        from django.conf import settings
        self.login()
        old_key = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        self.client.post("/logout/")
        self.client.cookies[settings.SESSION_COOKIE_NAME] = old_key  # replay the stolen/stale cookie
        self.assert_blocked()

    def test_expired_session_blocks_access(self):
        self.login()
        self.expire_session()
        self.assert_blocked()

    def test_expired_session_in_modal_redirects_to_login(self):
        self.login()
        self.expire_session()
        response = self.client.get("/listings/new/?modal=1", HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/login/"))

    def test_hidden_listing_not_visible_after_sign_out(self):
        self.item.is_active = False
        self.item.save()
        self.login()
        self.assertEqual(self.client.get(self.item_url + "/").status_code, 200)
        self.client.post("/logout/")
        self.assertEqual(self.client.get(self.item_url + "/").status_code, 404)

    def test_session_expires_after_inactivity_and_activity_extends_it(self):
        from django.conf import settings
        from django.contrib.sessions.models import Session
        self.assertLessEqual(settings.SESSION_COOKIE_AGE, 8 * 60 * 60)
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST)
        self.login()
        key = self.client.session.session_key
        first = Session.objects.get(pk=key).expire_date
        self.client.get("/profile/")
        self.assertGreaterEqual(Session.objects.get(pk=key).expire_date, first)

    def test_private_pages_are_not_cached(self):
        self.login()
        for path in self.PRIVATE_PAGES + (self.item_url + "/", "/"):
            cache = self.client.get(path).get("Cache-Control", "")
            self.assertIn("no-store", cache, path)
            self.assertIn("private", cache, path)

    def test_deactivated_user_is_signed_out(self):
        self.login()
        get_user_model().objects.filter(pk=self.user.pk).update(is_active=False)
        self.assert_blocked()

    def test_password_change_signs_out_other_sessions(self):
        from django.test import Client
        other_device = Client()
        other_device.force_login(self.user)
        self.login()
        response = self.client.post("/profile/password/", {
            "old_password": "test-password-381",
            "new_password1": "new-strong-pass-927", "new_password2": "new-strong-pass-927"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/profile/").status_code, 200)  # current device stays signed in
        self.assertEqual(other_device.get("/profile/").status_code, 302)

    def test_login_page_explains_why_after_redirect(self):
        response = self.client.get("/login/?next=/profile/listings/")
        self.assertContains(response, "Please sign in to continue")
        self.assertNotContains(self.client.get("/login/"), "Please sign in to continue")


import shutil
import tempfile
from datetime import timedelta
from io import StringIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import override_settings
from django.utils import timezone

from posts.models import Category, LostFoundPost, MarketItem
from .models import EmailVerification

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")


class DataRetentionTests(TestCase):
    """T22: account deletion, 30-day purge of student data, uploaded file cleanup, indexes."""

    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        User = get_user_model()
        self.user = User.objects.create_user("leaver@kbtu.kz", "test-password-381")
        self.other = User.objects.create_user("stayer@kbtu.kz", "test-password-381")
        self.market = Category.objects.create(name="Test books", section="market")
        self.lost = Category.objects.create(name="Test cards", section="lostfound")
        self.old = timezone.now() - timedelta(days=31)
        self.recent = timezone.now() - timedelta(days=10)

    def sale(self, author, title="Book", **extra):
        return MarketItem.objects.create(author=author, title=title, description="d", category=self.market,
                                         price=100, condition="used", **extra)

    def found(self, author, title="Card", **extra):
        return LostFoundPost.objects.create(author=author, title=title, description="d", category=self.lost,
                                            kind="found", location="Library", event_date="2026-11-01", **extra)

    def photo(self, name="photo.png"):
        return SimpleUploadedFile(name, PNG, content_type="image/png")

    def stored(self, field):
        return field.storage.exists(field.name)

    def purge(self, *args):
        out = StringIO()
        with self.captureOnCommitCallbacks(execute=True):
            call_command("purge_old_data", *args, stdout=out)
        return out.getvalue()

    # Deleting an account

    def test_delete_account_needs_password_and_confirmation(self):
        self.client.force_login(self.user)
        self.assertContains(self.client.get("/profile/delete/"), "Delete my account")
        for data in ({"password": "wrong", "confirm": "on"}, {"password": "test-password-381"}):
            self.assertEqual(self.client.post("/profile/delete/", data).status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertIsNone(self.user.deactivated_at)

    def test_delete_account_signs_out_and_hides_listings(self):
        item = self.sale(self.user, "Leaver's lamp")
        self.client.force_login(self.user)
        response = self.client.post("/profile/delete/", {"password": "test-password-381", "confirm": "on"})
        self.assertRedirects(response, "/")
        self.user.refresh_from_db()
        item.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertIsNotNone(self.user.deactivated_at)
        self.assertFalse(item.is_active)
        self.assertNotContains(self.client.get("/"), "Leaver&#x27;s lamp")
        self.assertEqual(self.client.get(item.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get("/profile/").status_code, 302)
        login = self.client.post("/login/", {"username": self.user.email, "password": "test-password-381"})
        self.assertEqual(login.status_code, 200)

    # Purge after the retention period

    def test_purge_erases_deleted_accounts_with_listings_and_files(self):
        self.user.avatar = self.photo("avatar.png")
        self.user.is_active = False
        self.user.deactivated_at = self.old
        self.user.save()
        sale = self.sale(self.user, image=self.photo())
        lost = self.found(self.user, image=self.photo())
        files = [self.user.avatar, sale.image, lost.image]
        self.assertTrue(all(self.stored(f) for f in files))

        output = self.purge()

        self.assertFalse(get_user_model().objects.filter(pk=self.user.pk).exists())
        self.assertFalse(MarketItem.objects.exists() or LostFoundPost.objects.exists())
        self.assertFalse(any(self.stored(f) for f in files))
        self.assertIn("Deleted 1 deleted account(s), 2 listing(s)", output)

    def test_purge_keeps_recently_deleted_and_admin_disabled_accounts(self):
        User = get_user_model()
        recent = User.objects.create_user("recent@kbtu.kz", "x", is_active=False, deactivated_at=self.recent)
        disabled = User.objects.create_user("disabled@kbtu.kz", "x", is_active=False)
        User.objects.filter(pk=disabled.pk).update(date_joined=self.old)
        self.purge()
        self.assertTrue(User.objects.filter(pk__in=[recent.pk, disabled.pk, self.other.pk]).count() == 3)

    def test_purge_erases_old_closed_listings_only(self):
        old_sold = self.sale(self.other, "Old sold", status="sold", image=self.photo())
        old_resolved = self.found(self.other, "Old resolved", status="resolved")
        new_sold = self.sale(self.other, "New sold", status="sold")
        old_open = self.sale(self.other, "Old but available")
        old_lost = self.found(self.other, "Old but open")
        MarketItem.objects.filter(pk__in=[old_sold.pk, old_open.pk]).update(updated_at=self.old)
        LostFoundPost.objects.filter(pk__in=[old_resolved.pk, old_lost.pk]).update(updated_at=self.old)
        MarketItem.objects.filter(pk=new_sold.pk).update(updated_at=self.recent)

        self.purge()

        self.assertEqual(set(MarketItem.objects.values_list("title", flat=True)), {"New sold", "Old but available"})
        self.assertEqual(list(LostFoundPost.objects.values_list("title", flat=True)), ["Old but open"])
        self.assertFalse(self.stored(old_sold.image))

    def test_purge_erases_expired_verification_codes(self):
        EmailVerification.create_for("new@kbtu.kz")
        EmailVerification.create_for("old@kbtu.kz")
        EmailVerification.objects.filter(email="old@kbtu.kz").update(expires_at=timezone.now() - timedelta(minutes=1))
        self.purge()
        self.assertEqual(list(EmailVerification.objects.values_list("email", flat=True)), ["new@kbtu.kz"])

    def test_dry_run_and_custom_period(self):
        sold = self.sale(self.other, status="sold")
        MarketItem.objects.filter(pk=sold.pk).update(updated_at=self.recent)
        self.assertIn("Would delete 0 deleted account(s), 1 listing(s)", self.purge("--dry-run", "--days", "7"))
        self.assertTrue(MarketItem.objects.exists())
        self.purge("--days", "7")
        self.assertFalse(MarketItem.objects.exists())

    # Files and indexes

    def test_deleting_or_replacing_a_photo_removes_the_old_file(self):
        item = self.sale(self.other, image=self.photo("first.png"))
        first = item.image.name
        with self.captureOnCommitCallbacks(execute=True):
            item.image = self.photo("second.png")
            item.save()
        self.assertFalse(item.image.storage.exists(first))
        self.assertTrue(self.stored(item.image))
        second = item.image.name
        with self.captureOnCommitCallbacks(execute=True):
            item.delete()
        self.assertFalse(MarketItem.image.field.storage.exists(second))

    def test_feed_and_retention_indexes_exist(self):
        with connection.cursor() as cursor:
            for table in (MarketItem._meta.db_table, LostFoundPost._meta.db_table):
                names = set(connection.introspection.get_constraints(cursor, table))
                for suffix in ("feed", "pickup", "closed"):
                    self.assertIn(f"{table}_{suffix}", names)

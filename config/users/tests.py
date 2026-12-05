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

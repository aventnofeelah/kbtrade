from django.contrib.auth import get_user_model
from django.test import TestCase

from .models import Category, LostFoundPost, MarketItem


class ListingTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("owner@kbtu.kz", "test-password-381")
        self.other = get_user_model().objects.create_user("other@kbtu.kz", "test-password-381")
        self.category = Category.objects.create(name="Test electronics", section="market")
        self.lost_category = Category.objects.create(name="Test keys", section="lostfound")
        self.data = {"kind": "sale", "title": "Desk lamp", "description": "Good condition",
                     "category": self.category.pk, "price": "4500", "condition": "used",
                     "location": "Campus", "pickup_area": "library", "status": "active", "is_active": "on"}

    def test_create_assigns_logged_in_author(self):
        self.client.force_login(self.user)
        response = self.client.post("/listings/new/", {**self.data, "author": self.other.pk})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(MarketItem.objects.get().author, self.user)

    def test_conditional_validation(self):
        self.client.force_login(self.user)
        for changes in ({"price": "-1"}, {"price": ""}, {"category": self.lost_category.pk}):
            response = self.client.post("/listings/new/", {**self.data, **changes})
            self.assertEqual(response.status_code, 200)
            self.assertFalse(MarketItem.objects.exists())

    def test_lost_requires_location_and_date(self):
        self.client.force_login(self.user)
        data = {**self.data, "kind": "lost", "category": self.lost_category.pk,
                "price": "", "condition": "", "location": "", "event_date": "", "status": "open"}
        self.client.post("/listings/new/", data)
        self.assertFalse(LostFoundPost.objects.exists())
        response = self.client.post("/listings/new/", {**data, "location": "Library", "event_date": "2026-01-01"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(LostFoundPost.objects.get().kind, "lost")

    def test_edit_and_delete_are_owner_only(self):
        item = MarketItem.objects.create(author=self.user, title="Private lamp", description="Lamp",
                                        category=self.category, price=4500, condition="used")
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(f"/listings/market/{item.pk}/edit/", self.data).status_code, 404)
        self.assertEqual(self.client.post(f"/listings/market/{item.pk}/delete/").status_code, 404)
        self.client.force_login(self.user)
        response = self.client.post(f"/listings/market/{item.pk}/edit/", {**self.data, "price": "3000", "status": "sold"})
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.price, 3000)
        self.assertEqual(item.status, "sold")
        self.client.get(f"/listings/market/{item.pk}/delete/")
        self.assertTrue(MarketItem.objects.filter(pk=item.pk).exists())
        self.client.post(f"/listings/market/{item.pk}/delete/")
        self.assertFalse(MarketItem.objects.filter(pk=item.pk).exists())

    def test_hidden_items_are_private(self):
        item = MarketItem.objects.create(author=self.user, title="Hidden lamp", description="Lamp",
                                        category=self.category, price=4500, condition="used", is_active=False)
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Hidden lamp")
        self.assertEqual(self.client.get(f"/listings/market/{item.pk}/").status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(f"/listings/market/{item.pk}/").status_code, 200)

    def test_creation_requires_login(self):
        response = self.client.post("/listings/new/", self.data)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(MarketItem.objects.exists())

    def test_legacy_lost_creation_defaults_to_lost(self):
        self.client.force_login(self.user)
        response = self.client.get("/lost-found/new/")
        self.assertEqual(response.context["form"]["kind"].value(), "lost")

    def test_modal_url_still_renders_full_page_without_ajax(self):
        self.client.force_login(self.user)
        response = self.client.get("/listings/new/?modal=1")
        self.assertContains(response, '<html lang="en">')
        fragment = self.client.get("/listings/new/?modal=1", HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertNotContains(fragment, '<html lang="en">')
        self.assertContains(fragment, 'data-listing-form')

    def test_upload_persists_and_can_be_removed(self):
        import tempfile
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        image = BytesIO()
        Image.new("RGB", (20, 20), "yellow").save(image, format="PNG")
        self.client.force_login(self.user)
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            response = self.client.post("/listings/new/", {
                **self.data, "image": SimpleUploadedFile("item.png", image.getvalue(), content_type="image/png")})
            self.assertEqual(response.status_code, 302)
            item = MarketItem.objects.get()
            self.assertTrue(item.image.storage.exists(item.image.name))
            self.client.post(f"/listings/market/{item.pk}/edit/", {**self.data, "remove_image": "on"})
            item.refresh_from_db()
            self.assertFalse(item.image)

    def test_invalid_image_is_rejected(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.force_login(self.user)
        response = self.client.post("/listings/new/", {
            **self.data, "image": SimpleUploadedFile("item.png", b"not an image", content_type="image/png")})
        self.assertEqual(response.status_code, 200)
        self.assertIn("image", response.context["form"].errors)
        self.assertFalse(MarketItem.objects.exists())

    def test_search_and_category_filter_across_sections(self):
        MarketItem.objects.create(author=self.user, title="Desk lamp", description="Study light",
                                  category=self.category, price=4500, condition="used")
        LostFoundPost.objects.create(author=self.other, title="Lost keys", description="Blue keyring",
                                     category=self.lost_category, kind="lost", location="Library", event_date="2026-01-01")
        response = self.client.get("/", {"q": "Library"})
        self.assertContains(response, "Lost keys")
        self.assertNotContains(response, "Desk lamp")
        response = self.client.get("/", {"category": self.category.name})
        self.assertContains(response, "Desk lamp")
        self.assertNotContains(response, "Lost keys")
        response = self.client.get("/", {"kind": "sale"})
        self.assertNotContains(response, "Lost keys")


class PickupAndContactTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user("owner@kbtu.kz", "test-password-381", first_name="Aru")
        self.other = User.objects.create_user("other@kbtu.kz", "test-password-381")
        self.category = Category.objects.create(name="Test books", section="market")
        self.lost_category = Category.objects.create(name="Test bags", section="lostfound")
        self.sale = {"kind": "sale", "title": "Physics book", "description": "Clean pages",
                     "category": self.category.pk, "price": "3000", "condition": "used",
                     "location": "", "pickup_area": "library", "is_active": "on"}
        self.found = {"kind": "found", "title": "Black backpack", "description": "Near the stairs",
                      "category": self.lost_category.pk, "location": "Room 305",
                      "event_date": "2026-01-01", "pickup_area": "security", "is_active": "on"}

    def item(self, **extra):
        data = dict(author=self.user, title="Physics book", description="Clean pages",
                    category=self.category, price=3000, condition="used", pickup_area="library")
        data.update(extra)
        return MarketItem.objects.create(**data)

    def test_sale_requires_valid_pickup_area(self):
        self.client.force_login(self.user)
        for value in ("", "moon"):
            response = self.client.post("/listings/new/", {**self.sale, "pickup_area": value})
            self.assertIn("pickup_area", response.context["form"].errors)
        self.assertFalse(MarketItem.objects.exists())
        self.assertEqual(self.client.post("/listings/new/", self.sale).status_code, 302)
        item = MarketItem.objects.get()
        self.assertEqual(item.pickup_area, "library")
        self.assertEqual(item.get_pickup_area_display(), "Library")

    def test_found_requires_pickup_area_and_lost_ignores_it(self):
        self.client.force_login(self.user)
        response = self.client.post("/listings/new/", {**self.found, "pickup_area": ""})
        self.assertIn("pickup_area", response.context["form"].errors)
        self.assertEqual(self.client.post("/listings/new/", self.found).status_code, 302)
        self.assertEqual(LostFoundPost.objects.get().pickup_area, "security")
        lost = {**self.found, "kind": "lost", "title": "Lost bag", "pickup_area": "library"}
        self.assertEqual(self.client.post("/listings/new/", lost).status_code, 302)
        self.assertEqual(LostFoundPost.objects.get(kind="lost").pickup_area, "")

    def test_form_explains_university_email_contact(self):
        self.client.force_login(self.user)
        response = self.client.get("/listings/new/")
        self.assertContains(response, "owner@kbtu.kz")
        self.assertContains(response, 'name="pickup_area"')

    def test_detail_shows_university_contact_only_to_signed_in_students(self):
        item = self.item()
        url = item.get_absolute_url()
        response = self.client.get(url)
        self.assertNotContains(response, "owner@kbtu.kz")
        self.assertContains(response, "Library")
        self.client.force_login(self.other)
        response = self.client.get(url)
        self.assertContains(response, "owner@kbtu.kz")
        self.assertContains(response, "mailto:owner@kbtu.kz?subject=")
        self.assertContains(response, "Physics%20book")

    def test_contact_hidden_for_non_university_author(self):
        outsider = get_user_model().objects.create_user("admin@example.com", "test-password-381")
        item = self.item(author=outsider)
        self.client.force_login(self.other)
        response = self.client.get(item.get_absolute_url())
        self.assertNotContains(response, "admin@example.com")

    def test_owner_can_toggle_status(self):
        item = self.item()
        url = f"/listings/market/{item.pk}/status/"
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        item.refresh_from_db()
        self.assertEqual(item.status, "sold")
        self.client.post(url)
        item.refresh_from_db()
        self.assertEqual(item.status, "active")
        lost = LostFoundPost.objects.create(author=self.user, title="Bag", description="Bag", kind="found",
                                            category=self.lost_category, location="Hall", event_date="2026-01-01")
        self.client.post(f"/listings/lostfound/{lost.pk}/status/")
        lost.refresh_from_db()
        self.assertEqual(lost.status, "resolved")

    def test_detail_lists_related_items(self):
        item = self.item()
        self.item(title="Chemistry notes")
        self.item(title="Hidden notes", is_active=False)
        response = self.client.get(item.get_absolute_url())
        self.assertContains(response, "Chemistry notes")
        self.assertNotContains(response, "Hidden notes")
        self.assertNotIn(item, response.context["related"])


class ExtraContactTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user("seller@kbtu.kz", "test-password-381")
        self.other = User.objects.create_user("buyer@kbtu.kz", "test-password-381")
        self.category = Category.objects.create(name="Test gadgets", section="market")
        self.data = {"kind": "sale", "title": "USB hub", "description": "Works",
                     "category": self.category.pk, "price": "2000", "condition": "used",
                     "pickup_area": "main", "is_active": "on"}

    def post(self, **changes):
        self.client.force_login(self.user)
        return self.client.post("/listings/new/", {**self.data, **changes})

    def test_contacts_are_optional(self):
        self.assertEqual(self.post().status_code, 302)
        item = MarketItem.objects.get()
        self.assertEqual((item.contact_phone, item.contact_telegram), ("", ""))

    def test_phone_is_normalized(self):
        for raw in ("8 (707) 123-45-67", "+7 707 123 45 67", "7071234567"):
            MarketItem.objects.all().delete()
            self.assertEqual(self.post(contact_phone=raw).status_code, 302, raw)
            self.assertEqual(MarketItem.objects.get().contact_phone, "+77071234567")

    def test_invalid_phone_rejected(self):
        for raw in ("12345", "call me", "+7 707 123 45 67 89 00 11"):
            response = self.post(contact_phone=raw)
            self.assertIn("contact_phone", response.context["form"].errors, raw)
        self.assertFalse(MarketItem.objects.exists())

    def test_telegram_is_normalized(self):
        for raw in ("@kbtu_seller", "kbtu_seller", "https://t.me/kbtu_seller"):
            MarketItem.objects.all().delete()
            self.assertEqual(self.post(contact_telegram=raw).status_code, 302, raw)
            self.assertEqual(MarketItem.objects.get().contact_telegram, "kbtu_seller")

    def test_invalid_telegram_rejected(self):
        for raw in ("@abc", "@bad name", "@1starts_with_digit"):
            response = self.post(contact_telegram=raw)
            self.assertIn("contact_telegram", response.context["form"].errors, raw)
        self.assertFalse(MarketItem.objects.exists())

    def test_contacts_shown_only_to_signed_in_students(self):
        self.post(contact_phone="87071234567", contact_telegram="@kbtu_seller")
        url = MarketItem.objects.get().get_absolute_url()
        self.client.logout()
        response = self.client.get(url)
        self.assertNotContains(response, "kbtu_seller")
        self.assertNotContains(response, "7071234567")
        self.client.force_login(self.other)
        response = self.client.get(url)
        self.assertContains(response, 'href="https://t.me/kbtu_seller"')
        self.assertContains(response, 'href="tel:+77071234567"')
        self.assertContains(response, "+7 707 123 45 67")

    def test_new_listing_prefills_contacts_from_last_listing(self):
        self.post(contact_phone="87071234567", contact_telegram="kbtu_seller")
        response = self.client.get("/listings/new/")
        form = response.context["form"]
        self.assertEqual(form["contact_phone"].value(), "+77071234567")
        self.assertEqual(form["contact_telegram"].value(), "kbtu_seller")

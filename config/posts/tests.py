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
        response = self.client.get("/listings/")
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
        response = self.client.get("/listings/", {"q": "Library"})
        self.assertContains(response, "Lost keys")
        self.assertNotContains(response, "Desk lamp")
        response = self.client.get("/listings/", {"category": self.category.name})
        self.assertContains(response, "Desk lamp")
        self.assertNotContains(response, "Lost keys")
        response = self.client.get("/listings/", {"kind": "sale"})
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


class FeedFilterTests(TestCase):
    """T20: pickup-area filter; search, filters, sorting and pagination run in the database."""

    def setUp(self):
        self.user = get_user_model().objects.create_user("feed@kbtu.kz", "test-password-381")
        self.books = Category.objects.create(name="Test books", section="market")
        self.keys = Category.objects.create(name="Test keys", section="lostfound")

    def sale(self, title, area="library", **extra):
        return MarketItem.objects.create(author=self.user, title=title, description="Item", category=self.books,
                                         price=1000, condition="used", pickup_area=area, **extra)

    def post(self, title, kind="found", area="security", **extra):
        return LostFoundPost.objects.create(author=self.user, title=title, description="Item", category=self.keys,
                                            kind=kind, location="Hall", event_date="2026-01-01",
                                            pickup_area=area, **extra)

    def titles(self, response):
        return [item.title for item in response.context["items"]]

    def test_pickup_filter_across_sections(self):
        self.sale("Dorm kettle", area="dorm")
        self.sale("Library book", area="library")
        self.post("Dorm keys", area="dorm")
        self.post("Lost dorm card", kind="lost", area="")
        response = self.client.get("/listings/", {"pickup": "dorm"})
        self.assertEqual(sorted(self.titles(response)), ["Dorm kettle", "Dorm keys"])
        self.assertEqual(response.context["total"], 2)
        self.assertEqual(response.context["pickup"], "dorm")

    def test_unknown_pickup_value_is_ignored(self):
        self.sale("Library book")
        response = self.client.get("/listings/", {"pickup": "moon"})
        self.assertEqual(self.titles(response), ["Library book"])
        self.assertEqual(response.context["pickup"], "")

    def test_pickup_combines_with_other_filters(self):
        self.sale("Calculus book", area="dorm")
        self.sale("Physics book", area="dorm")
        self.sale("Calculus notes", area="library")
        self.post("Calculus keys", area="dorm")
        response = self.client.get("/listings/", {"pickup": "dorm", "q": "calculus", "kind": "sale",
                                         "category": self.books.name})
        self.assertEqual(self.titles(response), ["Calculus book"])

    def test_search_matches_pickup_area_name(self):
        self.sale("Desk lamp", area="library")
        self.sale("Chair", area="dorm")
        response = self.client.get("/listings/", {"q": "Library"})
        self.assertEqual(self.titles(response), ["Desk lamp"])

    def test_sorting_and_pagination_across_sections(self):
        from datetime import timedelta
        from django.utils import timezone
        start = timezone.now() - timedelta(days=30)
        for i in range(15):
            item = self.sale(f"Item {i:02d}") if i % 2 else self.post(f"Item {i:02d}")
            type(item).objects.filter(pk=item.pk).update(created_at=start + timedelta(hours=i))
        page1 = self.client.get("/listings/")
        self.assertEqual(page1.context["total"], 15)
        self.assertEqual(self.titles(page1), [f"Item {i:02d}" for i in range(14, 2, -1)])
        page2 = self.client.get("/listings/", {"page": 2})
        self.assertEqual(self.titles(page2), ["Item 02", "Item 01", "Item 00"])
        oldest = self.client.get("/listings/", {"sort": "oldest"})
        self.assertEqual(self.titles(oldest)[:3], ["Item 00", "Item 01", "Item 02"])

    def test_feed_query_count_does_not_grow_with_listings(self):
        def count_queries():
            from django.db import connection
            from django.test.utils import CaptureQueriesContext
            with CaptureQueriesContext(connection) as ctx:
                self.client.get("/listings/")
            return len(ctx.captured_queries)
        for i in range(3):
            self.sale(f"Few {i}")
            self.post(f"Few post {i}")
        few = count_queries()
        for i in range(30):
            self.sale(f"Many {i}")
            self.post(f"Many post {i}")
        self.assertEqual(count_queries(), few)

    def test_filter_state_is_kept_in_form_and_pagination(self):
        for i in range(13):
            self.sale(f"Dorm item {i}", area="dorm")
        response = self.client.get("/listings/", {"pickup": "dorm"})
        self.assertContains(response, 'aria-current="true">Dormitory')
        self.assertContains(response, '<input type="hidden" name="pickup" value="dorm">')
        self.assertContains(response, "pickup=dorm&amp;page=2")

    def test_pickup_select_hidden_on_lost_tab(self):
        self.assertContains(self.client.get("/listings/"), "<h2>Pickup area</h2>")
        self.assertNotContains(self.client.get("/listings/", {"kind": "lost"}), "<h2>Pickup area</h2>")
        self.assertNotContains(self.client.get("/lost-found/", {"kind": "lost"}), "<h2>Pickup area</h2>")

    def test_card_shows_pickup_area(self):
        self.sale("Library book", area="library")
        self.assertContains(self.client.get("/listings/"), "Library")

    def test_feed_loads_only_the_current_page(self):
        from django.db.models.signals import post_init
        for i in range(20):
            self.sale(f"Sale {i}")
            self.post(f"Post {i}")
        loaded = []
        def track(sender, instance, **kwargs):
            loaded.append(instance)
        post_init.connect(track, sender=MarketItem)
        post_init.connect(track, sender=LostFoundPost)
        try:
            response = self.client.get("/listings/")
        finally:
            post_init.disconnect(track, sender=MarketItem)
            post_init.disconnect(track, sender=LostFoundPost)
        self.assertEqual(response.context["total"], 40)
        self.assertEqual(len(loaded), 12)  # one page, not all 40 listings


from unittest import mock

from django.db import OperationalError
from django.test import override_settings


class FeedRetryTests(TestCase):
    """T16: the feed reads from the database and shows a Retry state when it can't."""

    def setUp(self):
        self.user = get_user_model().objects.create_user("retry@kbtu.kz", "test-password-381")
        self.category = Category.objects.create(name="Test lamps", section="market")
        MarketItem.objects.create(author=self.user, title="Stored lamp", description="d",
                                  category=self.category, price=100, condition="used")

    def test_feed_lists_listings_from_the_database(self):
        response = self.client.get("/listings/")
        self.assertContains(response, "Stored lamp")
        self.assertNotContains(response, "data-retry-state")
        MarketItem.objects.create(author=self.user, title="Added later", description="d",
                                  category=self.category, price=100, condition="used")
        self.assertContains(self.client.get("/listings/"), "Added later")

    def test_database_error_shows_retry_state(self):
        with mock.patch("posts.views.Paginator.get_page", side_effect=OperationalError("database is locked")), \
                self.assertLogs("posts.views", "ERROR"):
            response = self.client.get("/marketplace/?q=lamp&pickup=library")
        self.assertEqual(response.status_code, 503)
        self.assertContains(response, "data-retry-state", status_code=503)
        self.assertContains(response, "load listings.", status_code=503)
        # Retry keeps the search and filters, and the filter form stays filled in.
        self.assertContains(response, 'href="/marketplace/?q=lamp&amp;pickup=library" data-retry', status_code=503)
        self.assertContains(response, 'value="lamp"', status_code=503)
        self.assertNotContains(response, "Stored lamp", status_code=503)
        self.assertNotContains(response, "listings to explore", status_code=503)

    def test_retry_state_for_signed_in_user(self):
        self.client.force_login(self.user)
        with mock.patch("posts.views._feed_page", side_effect=OperationalError("timeout")), \
                self.assertLogs("posts.views", "ERROR"):
            response = self.client.get("/listings/")
        self.assertContains(response, "data-retry-state", status_code=503)
        self.assertEqual(self.client.get("/listings/").status_code, 200)

    @override_settings(DEBUG=False)
    def test_server_error_page_offers_retry(self):
        from django.template.loader import render_to_string
        html = render_to_string("500.html")
        self.assertIn("Retry", html)
        self.assertIn("/static/css/site.css", html)


class PageStructureTests(TestCase):
    """Home page plus separate Marketplace, Lost & Found and search pages."""

    def setUp(self):
        self.user = get_user_model().objects.create_user("pages@kbtu.kz", "test-password-381")
        self.books = Category.objects.create(name="Test books", section="market")
        self.tech = Category.objects.create(name="Test tech", section="market")
        self.keys = Category.objects.create(name="Test keys", section="lostfound")

    def sale(self, title, category=None, **extra):
        return MarketItem.objects.create(author=self.user, title=title, description="d", price=100,
                                         condition="used", category=category or self.books, **extra)

    def post(self, title, kind="lost", **extra):
        return LostFoundPost.objects.create(author=self.user, title=title, description="d", category=self.keys,
                                            kind=kind, location="Library", event_date="2026-11-01", **extra)

    @staticmethod
    def counts(response):
        # Categories seeded by migrations are listed too; only look at this test's ones.
        return {name: n for name, n in response.context["categories"] if name.startswith("Test ")}

    def test_home_shows_both_sections_with_newest_available_items(self):
        self.sale("Fresh textbook")
        self.sale("Sold textbook", status="sold")
        self.sale("Hidden textbook", is_active=False)
        self.post("Lost keys")
        self.post("Found card", kind="found")
        self.post("Returned wallet", kind="found", status="resolved")
        response = self.client.get("/")
        self.assertTemplateUsed(response, "campus_home.html")
        self.assertContains(response, "Fresh textbook")
        self.assertContains(response, "Lost keys")
        for hidden in ("Sold textbook", "Hidden textbook", "Returned wallet"):
            self.assertNotContains(response, hidden)
        self.assertEqual((response.context["market_count"], response.context["lost_count"],
                          response.context["found_count"]), (1, 1, 1))
        self.assertNotContains(response, "data-filter-panel")
        self.assertContains(response, 'href="/marketplace/" class="selected" aria-current="page"', count=0)
        self.assertContains(response, 'class="selected" aria-current="page">Home')

    def test_old_feed_links_on_home_go_to_listings_page(self):
        self.assertRedirects(self.client.get("/", {"q": "lamp", "kind": "sale"}), "/listings/?q=lamp&kind=sale")

    def test_home_database_error_shows_retry(self):
        from unittest import mock
        from django.db import OperationalError
        with mock.patch.object(type(MarketItem.objects.none()), "count", side_effect=OperationalError("down")), \
                self.assertLogs("posts.views", "ERROR"):
            response = self.client.get("/")
        self.assertContains(response, "data-retry-state", status_code=503)

    def test_marketplace_lists_only_sales_with_category_counts(self):
        self.sale("Algebra book")
        self.sale("Old laptop", category=self.tech)
        self.post("Lost keys")
        response = self.client.get("/marketplace/")
        self.assertContains(response, "Algebra book")
        self.assertNotContains(response, "Lost keys")
        self.assertEqual(self.counts(response), {"Test books": 1, "Test tech": 1})
        self.assertContains(response, 'class="selected" aria-current="page">Marketplace')
        # Counts follow the search, and picking a category narrows the grid.
        response = self.client.get("/marketplace/", {"q": "laptop"})
        self.assertEqual(self.counts(response), {"Test books": 0, "Test tech": 1})
        response = self.client.get("/marketplace/", {"category": "Test tech"})
        self.assertEqual([item.title for item in response.context["items"]], ["Old laptop"])

    def test_lost_and_found_tabs(self):
        self.post("Lost keys")
        self.post("Found card", kind="found")
        self.sale("Algebra book")
        all_items = self.client.get("/lost-found/")
        self.assertEqual({i.title for i in all_items.context["items"]}, {"Lost keys", "Found card"})
        self.assertEqual(self.counts(all_items), {"Test keys": 2})
        found = self.client.get("/lost-found/", {"kind": "found"})
        self.assertEqual([i.title for i in found.context["items"]], ["Found card"])
        self.assertContains(found, 'aria-current="page">Found')
        # A kind from another section is ignored on this page.
        self.assertEqual(self.client.get("/lost-found/", {"kind": "sale"}).context["kind"], "lostfound")

    def test_detail_category_link_opens_its_section(self):
        item = self.post("Lost keys")
        self.assertContains(self.client.get(item.get_absolute_url()), 'href="/lost-found/?category=Test%20keys"')


class ThemeTests(TestCase):
    """Light / dark theme switch."""

    def test_every_page_has_the_switch_and_applies_the_theme_before_paint(self):
        get_user_model().objects.create_user("theme@kbtu.kz", "test-password-381")
        for path in ("/", "/marketplace/", "/lost-found/", "/login/"):
            response = self.client.get(path)
            self.assertContains(response, 'data-theme-toggle aria-label="Dark theme" aria-pressed="false"')
            html = response.content.decode()
            # The theme is set in <head>, before the stylesheet and the page paint.
            self.assertLess(html.index("document.documentElement.dataset.theme"), html.index("css/site.css"))

    def test_stylesheet_defines_dark_theme(self):
        from django.contrib.staticfiles import finders
        css = open(finders.find("css/site.css")).read()
        self.assertIn(':root[data-theme="dark"]', css)
        self.assertIn("color-scheme:dark", css)

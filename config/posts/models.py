from django.db import models
from django.conf import settings
from django.urls import reverse

UNIVERSITY_EMAIL_DOMAIN = "@kbtu.kz"


class PickupArea(models.TextChoices):
    MAIN_BUILDING = "main", "Main building"
    LIBRARY = "library", "Library"
    CAFETERIA = "cafeteria", "Cafeteria"
    DORMITORY = "dorm", "Dormitory"
    SPORTS = "sports", "Sports hall"
    SECURITY = "security", "Security desk (main entrance)"
    OTHER = "other", "Other (see details)"


class BasePost(models.Model):
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="%(class)s_posts",
    )
    title = models.CharField(max_length=200)
    description = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)
    pickup_area = models.CharField(
        max_length=20, choices=PickupArea.choices, blank=True,
        help_text="Campus area where the item can be handed over.",
    )
    contact_phone = models.CharField(max_length=16, blank=True, help_text="Stored as +<digits>.")
    contact_telegram = models.CharField(max_length=32, blank=True, help_text="Username without @.")

    def get_absolute_url(self):
        return reverse("posts:detail", kwargs={"section": self.section, "pk": self.pk})

    @property
    def listing_kind(self):
        return "sale" if self.section == "market" else self.kind

    @property
    def contact_email(self):
        """Verified university address of the author, or None if it is not one."""
        email = (self.author.email or "").lower()
        return email if email.endswith(UNIVERSITY_EMAIL_DOMAIN) else None

    @property
    def phone_display(self):
        """+77071234567 -> +7 707 123 45 67; other formats are shown as stored."""
        p = self.contact_phone
        if len(p) == 12 and p.startswith("+7"):
            return f"+7 {p[2:5]} {p[5:8]} {p[8:10]} {p[10:]}"
        return p

    @property
    def is_closed(self):
        return self.status in ("sold", "resolved")

    class Meta:
        abstract = True
        ordering = ["-created_at"]
        indexes = [
            # Feed: active listings, newest first. Partial, because Django writes the
            # filter as `WHERE is_active`, which SQLite can't match to an (is_active, ...) index.
            models.Index(fields=["-created_at"], condition=models.Q(is_active=True),
                         name="%(app_label)s_%(class)s_feed"),
            models.Index(fields=["pickup_area"], name="%(app_label)s_%(class)s_pickup"),
            # Retention: closed listings by last change.
            models.Index(fields=["status", "updated_at"], name="%(app_label)s_%(class)s_closed"),
        ]


class LostFoundPost(BasePost):
    section = "lostfound"

    class Kind(models.TextChoices):
        LOST = "lost", "Lost"
        FOUND = "found", "Found"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RESOLVED = "resolved", "Resolved"

    category = models.ForeignKey(
        "Category",
        on_delete=models.PROTECT,
        limit_choices_to={"section": "lostfound"},
        related_name="lostfound_posts",
    )
    kind = models.CharField(max_length=5, choices=Kind.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    location = models.CharField(max_length=200)
    event_date = models.DateField()
    image = models.ImageField(upload_to="lostfound/%Y/%m/", blank=True)


class MarketItem(BasePost):
    section = "market"

    class Status(models.TextChoices):
        ACTIVE = "active", "Available"
        SOLD = "sold", "Sold"

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    image = models.ImageField(upload_to="market/%Y/%m/", blank=True)
    location = models.CharField(max_length=200, blank=True)

    class Condition(models.TextChoices):
        NEW = "new", "New"
        USED = "used", "Used"

    category = models.ForeignKey(
        "Category",
        on_delete=models.PROTECT,
        limit_choices_to={"section": "market"},
        related_name="market_items",
    )
    price = models.DecimalField(max_digits=10, decimal_places=2)
    condition = models.CharField(max_length=5, choices=Condition.choices)

class Category(models.Model):
    class Section(models.TextChoices):
        LOST_FOUND = "lostfound", "Lost/Found"
        MARKET = "market", "Market"

    name = models.CharField(max_length=100)
    section = models.CharField(max_length=10, choices=Section.choices)

    class Meta:
        verbose_name_plural = "categories"
        ordering = ["section", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["section", "name"], name="unique_category_name_per_section"
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.get_section_display()})"

# TODO: model for items pictures

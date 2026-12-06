"""Create an explicitly labelled local demo without modifying existing accounts."""
import secrets
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from posts.models import Category, LostFoundPost, MarketItem

DEMO_EMAIL = "demo@kbtu.kz"
DEMO_NOTE = "\n\nDemo listing for design review, not a real offer."

# kind, title, category, image file, price, condition, pickup area, location, days ago, description
ITEMS = [
    ("sale", "Calculus textbook, 8th edition", "Books & study", "book.png", 6000, "used", "library",
     "Library · Main building", 20, "Stewart, early transcendentals. A few pencil notes in chapters 2–4."),
    ("lost", "Wireless earbuds case", "Electronics", "earbuds.png", 0, "", "",
     "Main building · Cafeteria", 20, "White charging case, no earbuds inside. Lost around lunchtime."),
    ("sale", "Adjustable desk lamp", "Home & dorm", "lamp.png", 4500, "used", "dorm",
     "Dorm A · Common room", 20, "Warm and cold light, three brightness levels. USB powered."),
    ("found", "Keys with a blue keyring", "Accessories", "keys.png", 0, "", "security",
     "Main building · Lobby", 20, "Two keys on a blue fabric keyring. Left at the security desk."),
    ("sale", "Grey hoodie · Size M", "Clothing", "hoodie.png", 7000, "used", "dorm",
     "Dorm B · Lobby", 20, "Soft cotton hoodie, worn a few times. No stains."),
    ("sale", "1.7L electric kettle", "Home & dorm", "kettle.png", 5000, "used", "dorm",
     "Dorm B · Shared kitchen", 20, "Stainless steel, boils fast. Moving out, so it has to go."),
    ("found", "Compact navy umbrella", "Accessories", "umbrella.png", 0, "", "main",
     "Main building · West entrance", 20, "Folding umbrella found on the bench by the west entrance."),
    ("sale", "Wooden desk organizer", "Home & dorm", "organizer.png", 2500, "used", "dorm",
     "Dorm B · Lobby", 20, "Bamboo organizer with three sections for pens and notes."),
    # Photos below: Unsplash (unsplash.com/license), see static/images/demo/CREDITS.md.
    ("sale", "Casio fx-991 scientific calculator", "Electronics", "calculator.jpg", 3500, "used", "library",
     "Library · 1st floor", 1, "Allowed in most exams. Works perfectly, new battery last month."),
    ("sale", "Over-ear wireless headphones", "Electronics", "headphones.jpg", 18000, "used", "dorm",
     "Dorm A · Lobby", 2, "Noise cancelling, about 20 hours of battery. Comes with the cable and case."),
    ("sale", "65% mechanical keyboard", "Electronics", "keyboard.jpg", 22000, "used", "main",
     "Main building · Room 214", 3, "Hot-swap board with tactile switches and PBT keycaps. USB-C."),
    ("sale", "White sneakers, size 42", "Clothing", "sneakers.jpg", 15000, "used", "sports",
     "Sports hall · Entrance", 4, "Worn twice, too small for me. Original box included."),
    ("sale", "Hand-knitted teal scarf", "Clothing", "scarf.jpg", 4000, "new", "dorm",
     "Dorm B · Room 3", 5, "Knitted it myself, long and warm. Perfect for Almaty winters."),
    ("sale", "Espresso machine", "Home & dorm", "espresso.jpg", 45000, "used", "dorm",
     "Dorm A · Shared kitchen", 6, "Makes proper espresso and has a milk steamer. Descaled last week."),
    ("sale", "Wooden monitor riser with shelf", "Home & dorm", "monitor-riser.jpg", 6000, "used", "main",
     "Main building · Lobby", 8, "Raises the screen to eye level and frees up desk space."),
    ("sale", "Laptop backpack, fits 15 inch", "Accessories", "backpack.jpg", 9000, "used", "library",
     "Library · Entrance", 9, "Anti-theft zipper on the back, padded laptop pocket, USB port."),
    ("lost", "Black glasses on a reading book", "Accessories", "glasses.jpg", 0, "", "",
     "Library · 2nd floor reading room", 1, "Black frames, left on a table with an open book. I really need them."),
    ("lost", "Brown leather wallet", "Accessories", "wallet.jpg", 0, "", "",
     "Cafeteria · Near the cashier", 2, "Bifold wallet with my student ID inside. Reward for returning it."),
    ("found", "Green metal water bottle", "Accessories", "bottle.jpg", 0, "", "sports",
     "Sports hall · Bench by the court", 3, "Matte green bottle left after evening basketball."),
    ("found", "Lightning charging cable", "Electronics", "cable.jpg", 0, "", "main",
     "Main building · Room 304", 4, "White iPhone cable left plugged in after the lecture."),
]


class Command(BaseCommand):
    help = "Add local sample listings and a demo account (DEBUG only). Safe to run again."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo data can only be created with DEBUG=True.")
        User = get_user_model()
        user = User.objects.filter(email=DEMO_EMAIL).first()
        password = None
        if user is None:
            password = secrets.token_urlsafe(12)
            user = User.objects.create_user(DEMO_EMAIL, password, first_name="Demo", last_name="Student")

        existing = set(MarketItem.objects.filter(author=user).values_list("title", flat=True))
        existing |= set(LostFoundPost.objects.filter(author=user).values_list("title", flat=True))
        images = Path(settings.BASE_DIR) / "static" / "images" / "demo"
        created = 0
        for kind, title, category_name, image, price, condition, area, location, days, text in ITEMS:
            if title in existing:
                continue
            section = "market" if kind == "sale" else "lostfound"
            category, _ = Category.objects.get_or_create(section=section, name=category_name)
            data = dict(author=user, title=title, category=category, location=location,
                        pickup_area=area, description=text + DEMO_NOTE)
            if section == "market":
                item = MarketItem.objects.create(**data, price=price, condition=condition)
            else:
                item = LostFoundPost.objects.create(**data, kind=kind, event_date=date.today() - timedelta(days=days))
            with (images / image).open("rb") as source:
                item.image.save(image, File(source), save=True)
            # Spread the dates so the feed reads like real activity.
            type(item).objects.filter(pk=item.pk).update(created_at=timezone.now() - timedelta(days=days, hours=created))
            created += 1

        self.stdout.write(self.style.SUCCESS(f"Added {created} sample listing(s); {len(ITEMS) - created} already existed."))
        if password:
            self.stdout.write(f"Local demo sign-in:\nEmail: {user.email}\nPassword: {password}")

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from posts.models import LostFoundPost, MarketItem
from users.models import EmailVerification


class Command(BaseCommand):
    help = (
        "Erase student data past the retention period (FERPA): accounts deleted by "
        "their owners, closed listings (sold / resolved) and expired verification codes. "
        "Uploaded photos and avatars are removed from storage too. Run daily, e.g. from cron."
    )

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=settings.DATA_RETENTION_DAYS,
                            help="Retention period in days (default: %(default)s).")
        parser.add_argument("--dry-run", action="store_true",
                            help="Only report what would be deleted.")

    def handle(self, *args, days, dry_run, **options):
        if days < 1:
            self.stderr.write("--days must be at least 1")
            return
        now = timezone.now()
        cutoff = now - timedelta(days=days)

        users = get_user_model().objects.filter(is_active=False, deactivated_at__lte=cutoff)
        closed_market = MarketItem.objects.filter(status=MarketItem.Status.SOLD, updated_at__lte=cutoff)
        closed_lost = LostFoundPost.objects.filter(status=LostFoundPost.Status.RESOLVED, updated_at__lte=cutoff)
        codes = EmailVerification.objects.filter(expires_at__lte=now)

        if dry_run:
            counts = {
                "accounts": users.count(),
                "listings": sum(qs.filter(Q(author__in=users) | Q(pk__in=closed.values("pk"))).count()
                                for qs, closed in ((MarketItem.objects, closed_market),
                                                   (LostFoundPost.objects, closed_lost))),
                "codes": codes.count(),
            }
        else:
            with transaction.atomic():
                # Accounts first: their listings, photos and avatars go with them (CASCADE).
                _, by_model = users.delete()
                listings = by_model.get(MarketItem._meta.label, 0) + by_model.get(LostFoundPost._meta.label, 0)
                listings += closed_market.delete()[0] + closed_lost.delete()[0]
                counts = {
                    "accounts": by_model.get(get_user_model()._meta.label, 0),
                    "listings": listings,
                    "codes": codes.delete()[0],
                }

        verb = "Would delete" if dry_run else "Deleted"
        self.stdout.write(
            f"{verb} {counts['accounts']} deleted account(s), {counts['listings']} listing(s) "
            f"and {counts['codes']} expired verification code(s); retention {days} days."
        )

import logging
from itertools import chain

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import DatabaseError
from django.db.models import CharField, Q, Value
from django.urls import reverse_lazy
from django.views.generic import CreateView, ListView

from .forms import ListingForm, LostFoundFilterForm, LostFoundPostForm
from .models import Category, LostFoundPost, MarketItem, PickupArea

logger = logging.getLogger(__name__)


class LostFoundListView(ListView):
    model = LostFoundPost
    template_name = "lostfound.html"
    context_object_name = "posts"
    paginate_by = 12

    def get_queryset(self):
        qs = LostFoundPost.objects.filter(is_active=True).select_related(
            "category", "author"
        )

        self.filter_form = LostFoundFilterForm(self.request.GET or None)
        if self.filter_form.is_valid():
            data = self.filter_form.cleaned_data
            if data["q"]:
                qs = qs.filter(
                    Q(title__icontains=data["q"])
                    | Q(description__icontains=data["q"])
                    | Q(location__icontains=data["q"])
                )
            if data["kind"]:
                qs = qs.filter(kind=data["kind"])
            if data["category"]:
                qs = qs.filter(category=data["category"])
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_form"] = self.filter_form
        params = self.request.GET.copy()
        params.pop("page", None)
        context["querystring"] = params.urlencode()
        return context


class LostFoundCreateView(LoginRequiredMixin, CreateView):
    form_class = LostFoundPostForm
    template_name = "lostfound_create.html"
    success_url = reverse_lazy("posts:lostfound")

    def form_valid(self, form):
        form.instance.author = self.request.user
        messages.success(self.request, "Your post is published.")
        return super().form_valid(form)




FEED_PAGE_SIZE = 12


def feed(request, kind=None):
    """Campus feed. Filtering, sorting and pagination run in the database; only one page is loaded.

    If the database can't be reached the page still renders, with a Retry state and HTTP 503.
    """
    kind = kind or request.GET.get("kind", "")
    query = request.GET.get("q", "").strip()
    category = request.GET.get("category", "")
    pickup = request.GET.get("pickup", "")
    if pickup not in PickupArea.values:
        pickup = ""
    sort = "oldest" if request.GET.get("sort") == "oldest" else "newest"
    params = request.GET.copy()
    params.pop("page", None)
    context = {
        "kind": kind, "q": query, "selected_category": category, "sort": sort,
        "pickup": pickup, "pickup_choices": PickupArea.choices, "querystring": params.urlencode(),
    }
    try:
        context.update(_feed_page(request, kind, query, category, pickup, sort))
    except DatabaseError:
        logger.exception("Feed could not be loaded from the database")
        context.update(feed_error=True, items=[], total=0, page_obj=None, categories=[])
        return render(request, "feed.html", context, status=503)
    return render(request, "feed.html", context)


def _feed_page(request, kind, query, category, pickup, sort):
    filters = Q(is_active=True)
    if query:
        search = Q(title__icontains=query) | Q(description__icontains=query) | Q(location__icontains=query)
        # "library" should also find listings whose pickup area is the Library.
        areas = [value for value, label in PickupArea.choices if query.lower() in label.lower()]
        if areas:
            search |= Q(pickup_area__in=areas)
        filters &= search
    if category:
        filters &= Q(category__name=category)
    if pickup:
        filters &= Q(pickup_area=pickup)
    market = MarketItem.objects.filter(filters)
    lost = LostFoundPost.objects.filter(filters)
    if kind == "sale":
        lost = lost.none()
    elif kind in ("lost", "found", "lostfound"):
        market = market.none()
        if kind != "lostfound":
            lost = lost.filter(kind=kind)

    # One UNION query over both tables returns (section, id, date) rows, already sorted.
    # The paginator turns it into COUNT + LIMIT/OFFSET queries.
    def rows(qs, section):
        # order_by() drops the model's default ordering: only the combined query may be ordered.
        return qs.order_by().annotate(feed_section=Value(section, output_field=CharField())).values(
            "feed_section", "pk", "created_at")
    order = "created_at" if sort == "oldest" else "-created_at"
    combined = rows(market, "market").union(rows(lost, "lostfound"), all=True).order_by(order)
    page = Paginator(combined, FEED_PAGE_SIZE).get_page(request.GET.get("page"))

    # Load full objects only for the rows on this page, keeping the database order.
    page_rows = list(page.object_list)
    loaded = {}
    for section, model in (("market", MarketItem), ("lostfound", LostFoundPost)):
        ids = [row["pk"] for row in page_rows if row["feed_section"] == section]
        if ids:
            for item in model.objects.filter(pk__in=ids).select_related("category", "author"):
                loaded[section, item.pk] = item
    items = [loaded[row["feed_section"], row["pk"]] for row in page_rows]

    return {
        "page_obj": page, "items": items, "total": page.paginator.count,
        # Evaluated here so that a database error is caught above, not while rendering.
        "categories": list(Category.objects.values_list("name", flat=True).distinct().order_by("name")),
    }


def get_listing(section, pk, user, owner_only=False):
    models = {"market": MarketItem, "lostfound": LostFoundPost}
    if section not in models:
        raise Http404
    qs = models[section].objects.select_related("author", "category")
    if owner_only:
        qs = qs.filter(author=user)
    elif user.is_authenticated:
        qs = qs.filter(Q(is_active=True) | Q(author=user))
    else:
        qs = qs.filter(is_active=True)
    return get_object_or_404(qs, pk=pk)


def detail(request, section, pk):
    item = get_listing(section, pk, request.user)
    related = (type(item).objects.filter(is_active=True, category=item.category)
               .exclude(pk=item.pk).exclude(status__in=["sold", "resolved"])
               .select_related("category", "author")[:4])
    contact_subject = f"KBTrade: {item.title}"
    contact_body = f"Hi! I'm writing about your listing \"{item.title}\" on KBTrade: {request.build_absolute_uri(item.get_absolute_url())}"
    return render(request, "listing_detail.html", {
        "item": item, "related": related,
        "contact_subject": contact_subject, "contact_body": contact_body,
    })


@login_required
@require_http_methods(["POST"])
def toggle_status(request, section, pk):
    item = get_listing(section, pk, request.user, owner_only=True)
    open_status, closed_status = ("active", "sold") if section == "market" else ("open", "resolved")
    item.status = open_status if item.status == closed_status else closed_status
    item.save(update_fields=["status", "updated_at"])
    messages.success(request, f"Listing marked as {item.get_status_display().lower()}.")
    return redirect(item)


@login_required
def listing_form(request, section=None, pk=None, default_kind="sale"):
    item = get_listing(section, pk, request.user, owner_only=True) if pk else None
    initial = {"kind": request.GET.get("kind", default_kind)}
    if not item:
        # Reuse the contacts from the author's latest listing so they don't retype them.
        latest = max(chain(MarketItem.objects.filter(author=request.user).order_by("-created_at")[:1],
                           LostFoundPost.objects.filter(author=request.user).order_by("-created_at")[:1]),
                     key=lambda listing: listing.created_at, default=None)
        if latest:
            initial.update(contact_phone=latest.contact_phone, contact_telegram=latest.contact_telegram)
    form = ListingForm(request.POST if request.method == "POST" else None,
                       request.FILES or None, instance=item, initial=initial)
    if request.method == "POST" and form.is_valid():
        item = form.save(request.user)
        messages.success(request, "Your listing has been updated." if pk else "Your listing is live. Thanks for sharing!")
        return redirect(item)
    is_modal = request.GET.get("modal") == "1" and request.headers.get("X-Requested-With") == "XMLHttpRequest"
    template = "includes/listing_form.html" if is_modal else "listing_form.html"
    return render(request, template, {
        "form": form, "item": item,
        "form_action": request.path,
        "category_options": list(Category.objects.values("id", "name", "section")),
    })


@login_required
def my_listings(request):
    items = sorted(chain(MarketItem.objects.filter(author=request.user).select_related("category"),
                         LostFoundPost.objects.filter(author=request.user).select_related("category")),
                   key=lambda item: item.created_at, reverse=True)
    return render(request, "my_listings.html", {"items": items, "account_tab": "listings"})


@login_required
@require_http_methods(["GET", "POST"])
def delete_listing(request, section, pk):
    item = get_listing(section, pk, request.user, owner_only=True)
    if request.method == "POST":
        item.delete()
        messages.success(request, "Listing deleted.")
        return redirect("posts:my_listings")
    return render(request, "listing_delete.html", {"item": item})

import csv
import uuid
from datetime import date as date_type
from functools import wraps
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.views import LoginView, redirect_to_login
from django.core.paginator import Page, Paginator
from django.db import transaction
from django.db.models import Count, ProtectedError, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_POST
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from .cache import (
    get_active_announcements,
    get_active_categories,
    get_active_offers,
    get_cafe_settings,
    get_featured_menu_items,
    get_menu_page_cached,
)
from .models import CafeSettings, ContactInquiry
from .serializers import CafeSettingsSerializer
from .throttling import rate_limit_post
from .forms import (
    AnnouncementForm,
    CafeSettingsForm,
    CafeTableForm,
    CategoryForm,
    ContactInquiryForm,
    MenuItemCsvImportForm,
    MenuItemForm,
    OfferForm,
    ReservationCreateForm,
)
from menu.csv_import import (
    SAMPLE_COLUMNS,
    CsvUploadError,
    execute_menu_import,
    parse_menu_csv,
    validate_preview_rows,
)
from menu.models import Category, MenuItem
from offers.models import Offer
from announcements.models import Announcement
from reservations.models import CafeTable, Reservation
from reservations.notifications import send_contact_inquiry_notification
from reservations.services import (
    ReservationError,
    can_customer_cancel,
    cancel_reservation_by_customer,
    create_reservation,
    lookup_reservation,
    update_reservation_status,
)


def health_check(request):
    return JsonResponse({
        "status": "ok",
        "message": "Cafe backend is running",
    })


class CafeAPIView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        cafe = CafeSettings.load()
        return Response(CafeSettingsSerializer(cafe, context={"request": request}).data)


class AdminCafeAPIView(APIView):
    permission_classes = (IsAdminUser,)

    def _load_fresh(self):
        return CafeSettings.objects.get_or_create(pk=1)[0]

    def get(self, request):
        cafe = self._load_fresh()
        return Response(CafeSettingsSerializer(cafe, context={"request": request}).data)

    def _save_settings(self, request, *, partial):
        cafe = self._load_fresh()
        serializer = CafeSettingsSerializer(
            cafe,
            data=request.data,
            partial=partial,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def put(self, request):
        return self._save_settings(request, partial=False)

    def patch(self, request):
        return self._save_settings(request, partial=True)


def staff_only(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        user = request.user
        if user.is_authenticated and user.is_active and user.is_staff:
            return view_func(request, *args, **kwargs)
        if user.is_authenticated:
            messages.error(request, "Staff access is required to view the dashboard.")
        return redirect_to_login(request.get_full_path(), login_url=settings.LOGIN_URL)

    return _wrapped


def cafe_context():
    return {"cafe": get_cafe_settings()}


def home(request):
    context = cafe_context()
    context.update({
        "featured_items": get_featured_menu_items(limit=8),
        "offers": get_active_offers(limit=6),
        "announcements": get_active_announcements(limit=5),
    })
    return render(request, "customer/home.html", context)


def about(request):
    return render(request, "customer/about.html", cafe_context())


_MAX_INT64 = 9_223_372_036_854_775_807


def _parse_positive_int(raw_value):
    try:
        value = int(raw_value)
    except (TypeError, ValueError):
        return None
    if 0 < value <= _MAX_INT64:
        return value
    return None


def menu(request):
    context = cafe_context()
    raw_category = request.GET.get("category")
    search_query = request.GET.get("q", "").strip()
    categories = get_active_categories()
    active_category_id = None
    if raw_category:
        category_id = _parse_positive_int(raw_category)
        if category_id is not None:
            active_category_id = category_id
    if search_query:
        items = MenuItem.objects.select_related("category").filter(
            is_available=True,
            category__is_active=True,
        )
        if active_category_id is not None:
            items = items.filter(category_id=active_category_id)
        items = items.filter(
            Q(name__icontains=search_query) | Q(description__icontains=search_query)
        )
        paginator = Paginator(items, 12)
        page_obj = paginator.get_page(request.GET.get("page"))
    else:
        page_data = get_menu_page_cached(
            active_category_id,
            request.GET.get("page"),
            per_page=12,
        )
        paginator = Paginator([], page_data["per_page"])
        paginator.__dict__["count"] = page_data["total_count"]
        page_obj = Page(page_data["items"], page_data["page"], paginator)
    context.update({
        "categories": categories,
        "items": page_obj,
        "page_obj": page_obj,
        "active_category_id": active_category_id,
        "search_query": search_query,
    })
    return render(request, "customer/menu.html", context)


def offers(request):
    context = cafe_context()
    context["offers"] = get_active_offers()
    return render(request, "customer/offers.html", context)


def announcements(request):
    context = cafe_context()
    context["announcements"] = get_active_announcements()
    return render(request, "customer/announcements.html", context)


@rate_limit_post("html_contact", 10, 3600)
def contact(request):
    if request.method == "POST":
        form = ContactInquiryForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                inquiry = form.save()
                transaction.on_commit(
                    lambda inq=inquiry: send_contact_inquiry_notification(inq)
                )
            messages.success(request, "Thank you for contacting us. We will get back to you soon.")
            return redirect("contact")
    else:
        form = ContactInquiryForm()
    return render(request, "customer/contact.html", {**cafe_context(), "form": form})


@rate_limit_post("html_reservation_create", 10, 3600)
def reservation(request):
    context = cafe_context()
    if request.method == "POST":
        form = ReservationCreateForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            try:
                created_reservation, _ = create_reservation(
                    customer_name=data["customer_name"],
                    email=data["email"],
                    phone=data["phone"],
                    booking_date=data["booking_date"],
                    booking_time=data["booking_time"],
                    number_of_guests=data["number_of_guests"],
                    special_requests=data.get("special_requests", ""),
                    idempotency_key=data.get("idempotency_key") or None,
                )
            except ReservationError as exc:
                if exc.code == "invalid_phone":
                    form.add_error("phone", exc.message)
                elif exc.code in ("outside_hours", "midnight_overflow"):
                    form.add_error("booking_time", exc.message)
                elif exc.code == "past_datetime":
                    if data["booking_date"] < timezone.localdate():
                        form.add_error("booking_date", exc.message)
                    else:
                        form.add_error("booking_time", exc.message)
                else:
                    form.add_error(None, exc.message)
            else:
                request.session["last_reservation_reference"] = created_reservation.booking_reference
                return redirect(f"{reverse('reservation')}?submitted=1")
    else:
        if request.GET.get("submitted") == "1":
            reference = request.session.get("last_reservation_reference")
            if reference:
                submitted_reservation = (
                    Reservation.objects.select_related("table")
                    .filter(booking_reference=reference)
                    .first()
                )
                if submitted_reservation is not None:
                    context["reservation"] = submitted_reservation
                else:
                    request.session.pop("last_reservation_reference", None)
                    messages.info(
                        request,
                        "Your previous booking confirmation is no longer available.",
                    )
        else:
            request.session.pop("last_reservation_reference", None)
        form = ReservationCreateForm(initial={"idempotency_key": uuid.uuid4().hex})
    context["form"] = form
    return render(request, "customer/reservation.html", context)


def _booking_status_context(reservation_obj, reference="", phone=""):
    cafe = CafeSettings.load()
    if reservation_obj is not None:
        can_cancel, cancel_reason = can_customer_cancel(reservation_obj, cafe)
    else:
        can_cancel, cancel_reason = False, ""
    return {
        "cafe": cafe,
        "reservation": reservation_obj,
        "can_cancel": can_cancel,
        "cancel_reason": cancel_reason,
        "lookup_reference": reference,
        "lookup_phone": phone,
    }


@rate_limit_post("html_booking_lookup", 30, 3600)
def booking_status(request):
    reservation_obj = None
    reference = ""
    phone = ""
    if request.method == "POST":
        reference = request.POST.get("reference", "")
        phone = request.POST.get("phone", "")
        reservation_obj = lookup_reservation(reference, phone)
        if reservation_obj is None:
            messages.error(request, "No reservation matched that reference and phone number.")
    return render(
        request,
        "customer/booking_status.html",
        _booking_status_context(reservation_obj, reference=reference, phone=phone),
    )


@require_POST
@rate_limit_post("html_booking_cancel", 15, 3600)
def booking_cancel(request):
    reference = request.POST.get("reference", "")
    phone = request.POST.get("phone", "")
    reservation_obj = None
    try:
        reservation_obj, changed = cancel_reservation_by_customer(reference, phone)
    except ReservationError as exc:
        messages.error(request, exc.message)
        reservation_obj = lookup_reservation(reference, phone)
    else:
        if changed:
            messages.success(
                request,
                f"Reservation {reservation_obj.booking_reference} has been cancelled.",
            )
        else:
            messages.info(
                request,
                f"Reservation {reservation_obj.booking_reference} is already cancelled.",
            )
    return render(
        request,
        "customer/booking_status.html",
        _booking_status_context(reservation_obj, reference=reference, phone=phone),
    )


@method_decorator(rate_limit_post("dashboard_login", 10, 900), name="dispatch")
class ThrottledLoginView(LoginView):
    template_name = "dashboard/login.html"


@staff_only
def dashboard(request):
    today = timezone.localdate()
    reservation_counts = Reservation.objects.aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(status=Reservation.Status.PENDING)),
        confirmed=Count("id", filter=Q(status=Reservation.Status.CONFIRMED)),
    )
    context = cafe_context()
    context.update({
        "total_reservations": reservation_counts["total"],
        "pending_reservations": reservation_counts["pending"],
        "confirmed_reservations": reservation_counts["confirmed"],
        "total_menu_items": MenuItem.objects.count(),
        "active_offers": Offer.currently_active_qs().count(),
        "open_inquiries": ContactInquiry.objects.filter(is_resolved=False).count(),
        "today_reservations": Reservation.objects.filter(booking_date=today).select_related("table").order_by("booking_time"),
    })
    return render(request, "dashboard/index.html", context)


def _dashboard_crud(request, model, form_class, template_name, redirect_name, title, object_id=None):
    instance = get_object_or_404(model, pk=object_id) if object_id else None
    if request.method == "POST":
        if request.POST.get("delete") == "1" and instance:
            try:
                instance.delete()
                messages.success(request, f"{title} deleted.")
            except ProtectedError:
                messages.error(request, f"{title} could not be deleted because other records depend on it.")
            return redirect(redirect_name)
        form = form_class(request.POST, request.FILES, instance=instance)
        if form.is_valid():
            form.save()
            messages.success(request, f"{title} saved.")
            return redirect(redirect_name)
    else:
        form = form_class(instance=instance)
    return render(request, template_name, {**cafe_context(), "form": form, "object": instance, "title": title})


@staff_only
def dashboard_categories(request, object_id=None):
    if object_id is None:
        if request.method == "POST":
            form = CategoryForm(request.POST)
            if form.is_valid():
                form.save()
                messages.success(request, "Category saved.")
                return redirect("dashboard_categories")
        else:
            form = CategoryForm()
        return render(
            request,
            "dashboard/categories.html",
            {**cafe_context(), "form": form, "categories": Category.objects.all()},
        )
    return _dashboard_crud(request, Category, CategoryForm, "dashboard/form.html", "dashboard_categories", "Category", object_id)


@staff_only
def dashboard_menu(request, object_id=None):
    if object_id is None:
        if request.method == "POST":
            form = MenuItemForm(request.POST, request.FILES)
            if form.is_valid():
                form.save()
                messages.success(request, "Menu item saved.")
                return redirect("dashboard_menu")
        else:
            form = MenuItemForm()
        categories = list(Category.objects.all())
        form.fields["category"].widget.choices = [("", "---------")] + [
            (c.pk, str(c)) for c in categories
        ]
        items = MenuItem.objects.select_related("category").all()
        raw_q = request.GET.get("q", "").strip()
        raw_category = request.GET.get("category", "").strip()
        selected_category = None
        active_filters = {}
        if raw_q:
            items = items.filter(Q(name__icontains=raw_q) | Q(description__icontains=raw_q))
            active_filters["q"] = raw_q
        if raw_category:
            category_id = _parse_positive_int(raw_category)
            if category_id is not None:
                items = items.filter(category_id=category_id)
                selected_category = category_id
                active_filters["category"] = str(category_id)
        paginator = Paginator(items, 20)
        page_obj = paginator.get_page(request.GET.get("page"))
        filter_query = urlencode(active_filters)
        return render(
            request,
            "dashboard/menu.html",
            {
                **cafe_context(),
                "form": form,
                "items": page_obj,
                "page_obj": page_obj,
                "categories": categories,
                "selected_category": selected_category,
                "search_query": raw_q,
                "filter_query": filter_query,
            },
        )
    return _dashboard_crud(request, MenuItem, MenuItemForm, "dashboard/form.html", "dashboard_menu", "Menu item", object_id)


_MENU_IMPORT_SESSION_KEY = "menu_csv_import_rows"


@staff_only
def dashboard_menu_import(request):
    categories = Category.objects.all()
    form = MenuItemCsvImportForm()
    preview_rows = None
    preview_summary = None
    import_result = None

    if request.method == "POST":
        action = request.POST.get("action", "preview")

        if action == "cancel":
            request.session.pop(_MENU_IMPORT_SESSION_KEY, None)
            messages.info(request, "CSV import cancelled.")
            return redirect("dashboard_menu_import")

        if action == "confirm":
            raw_rows = request.session.pop(_MENU_IMPORT_SESSION_KEY, None)
            if not raw_rows:
                messages.error(request, "No pending CSV import found. Please upload your file again.")
                return redirect("dashboard_menu_import")
            import_result = execute_menu_import(raw_rows)
            messages.success(
                request,
                f"Import complete: {import_result['created']} created, "
                f"{import_result['skipped']} skipped, {import_result['failed']} failed.",
            )
            return render(
                request,
                "dashboard/menu_import.html",
                {
                    **cafe_context(),
                    "form": form,
                    "categories": categories,
                    "import_result": import_result,
                },
            )

        form = MenuItemCsvImportForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                raw_rows = parse_menu_csv(form.cleaned_data["csv_file"])
            except CsvUploadError as exc:
                form.add_error("csv_file", str(exc))
                request.session.pop(_MENU_IMPORT_SESSION_KEY, None)
            else:
                preview_rows, preview_summary = validate_preview_rows(raw_rows)
                request.session[_MENU_IMPORT_SESSION_KEY] = raw_rows
        else:
            request.session.pop(_MENU_IMPORT_SESSION_KEY, None)

    return render(
        request,
        "dashboard/menu_import.html",
        {
            **cafe_context(),
            "form": form,
            "categories": categories,
            "preview_rows": preview_rows,
            "preview_summary": preview_summary,
            "import_result": import_result,
        },
    )


@staff_only
def dashboard_menu_import_sample(request):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="menu_import_sample.csv"'
    writer = csv.writer(response)
    writer.writerow(SAMPLE_COLUMNS)
    first_cat = Category.objects.order_by("display_order", "name").values_list("name", flat=True).first()
    sample_category = first_cat or "Coffee"
    writer.writerow([
        "House Cappuccino",
        "Velvety steamed milk over double espresso.",
        sample_category,
        "180.00",
        "true",
        "false",
    ])
    return response


@staff_only
def dashboard_offers(request, object_id=None):
    if object_id is None:
        if request.method == "POST":
            form = OfferForm(request.POST)
            if form.is_valid():
                form.save()
                messages.success(request, "Offer saved.")
                return redirect("dashboard_offers")
        else:
            form = OfferForm()
        return render(request, "dashboard/offers.html", {**cafe_context(), "form": form, "offers": Offer.objects.all()})
    return _dashboard_crud(request, Offer, OfferForm, "dashboard/form.html", "dashboard_offers", "Offer", object_id)


@staff_only
def dashboard_announcements(request, object_id=None):
    if object_id is None:
        if request.method == "POST":
            form = AnnouncementForm(request.POST)
            if form.is_valid():
                form.save()
                messages.success(request, "Announcement saved.")
                return redirect("dashboard_announcements")
        else:
            form = AnnouncementForm()
        return render(request, "dashboard/announcements.html", {**cafe_context(), "form": form, "announcements": Announcement.objects.all()})
    return _dashboard_crud(request, Announcement, AnnouncementForm, "dashboard/form.html", "dashboard_announcements", "Announcement", object_id)


@staff_only
def dashboard_tables(request, object_id=None):
    if object_id is None:
        if request.method == "POST":
            form = CafeTableForm(request.POST)
            if form.is_valid():
                form.save()
                messages.success(request, "Table saved.")
                return redirect("dashboard_tables")
        else:
            form = CafeTableForm()
        return render(request, "dashboard/tables.html", {**cafe_context(), "form": form, "tables": CafeTable.objects.all()})
    return _dashboard_crud(request, CafeTable, CafeTableForm, "dashboard/form.html", "dashboard_tables", "Table", object_id)


def _csv_safe(value):
    text = "" if value is None else str(value)
    if text and (text[0] in ("=", "+", "-", "@", "\t", "\r") or text.lstrip()[:1] in ("=", "+", "-", "@", "\t", "\r")):
        return f"'{text}"
    return text


def _filter_reservations(request, emit_messages=False):
    reservations = Reservation.objects.select_related("table").all()
    valid_statuses = {choice.value for choice in Reservation.Status}
    raw_date = request.GET.get("date", "").strip()
    raw_status = request.GET.get("status", "").strip()
    raw_q = request.GET.get("q", "").strip()
    active_filters = {}

    if raw_date:
        try:
            parsed_date = date_type.fromisoformat(raw_date)
        except ValueError:
            if emit_messages:
                messages.error(request, "Invalid date filter ignored.")
        else:
            reservations = reservations.filter(booking_date=parsed_date)
            active_filters["date"] = parsed_date.isoformat()

    if raw_status:
        if raw_status in valid_statuses:
            reservations = reservations.filter(status=raw_status)
            active_filters["status"] = raw_status
        elif emit_messages:
            messages.error(request, "Invalid status filter ignored.")

    if raw_q:
        reservations = reservations.filter(
            Q(booking_reference__icontains=raw_q)
            | Q(customer_name__icontains=raw_q)
            | Q(phone__icontains=raw_q)
            | Q(email__icontains=raw_q)
        )
        active_filters["q"] = raw_q

    return reservations, active_filters


@staff_only
def dashboard_reservations(request):
    reservations, active_filters = _filter_reservations(request, emit_messages=True)
    filter_query = urlencode(active_filters)
    redirect_params = dict(active_filters)
    page_param = _parse_positive_int(request.GET.get("page"))
    if page_param is not None:
        redirect_params["page"] = str(page_param)
    redirect_query = urlencode(redirect_params)

    if request.method == "POST":
        redirect_url = reverse("dashboard_reservations")
        if redirect_query:
            redirect_url = f"{redirect_url}?{redirect_query}"

        reservation_id = _parse_positive_int(request.POST.get("reservation"))
        if reservation_id is None:
            messages.error(request, "Invalid reservation ID.")
            return redirect(redirect_url)

        reservation_obj = get_object_or_404(Reservation, pk=reservation_id)
        new_status = request.POST.get("status")
        try:
            _, changed = update_reservation_status(reservation_obj, new_status)
        except ReservationError as exc:
            messages.error(request, exc.message)
        else:
            if changed:
                messages.success(request, "Reservation status updated.")
            else:
                messages.info(request, "Reservation status was already set.")
        return redirect(redirect_url)

    paginator = Paginator(reservations, 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(request, "dashboard/reservations.html", {
        **cafe_context(),
        "reservations": page_obj,
        "page_obj": page_obj,
        "statuses": Reservation.Status.choices,
        "filter_query": filter_query,
        "redirect_query": redirect_query,
    })


@staff_only
def dashboard_reservations_export(request):
    reservations, _ = _filter_reservations(request, emit_messages=False)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="reservations.csv"'
    writer = csv.writer(response)
    writer.writerow([
        "Reference",
        "Customer",
        "Email",
        "Phone",
        "Date",
        "Start Time",
        "End Time",
        "Guests",
        "Table",
        "Status",
        "Special Requests",
    ])
    for item in reservations:
        writer.writerow([
            _csv_safe(item.booking_reference),
            _csv_safe(item.customer_name),
            _csv_safe(item.email),
            _csv_safe(item.phone),
            _csv_safe(item.booking_date.isoformat() if item.booking_date else ""),
            _csv_safe(item.booking_time.strftime("%H:%M") if item.booking_time else ""),
            _csv_safe(item.end_time.strftime("%H:%M") if item.end_time else ""),
            _csv_safe(item.number_of_guests),
            _csv_safe(item.table.table_number if item.table_id else ""),
            _csv_safe(item.get_status_display()),
            _csv_safe(item.special_requests),
        ])
    return response


@staff_only
def dashboard_inquiries(request):
    raw_status = request.GET.get("status", "").strip().lower()
    inquiries = ContactInquiry.objects.all()
    active_filters = {}
    if raw_status == "open":
        inquiries = inquiries.filter(is_resolved=False)
        active_filters["status"] = "open"
    elif raw_status == "resolved":
        inquiries = inquiries.filter(is_resolved=True)
        active_filters["status"] = "resolved"

    filter_query = urlencode(active_filters)
    redirect_params = dict(active_filters)
    page_param = _parse_positive_int(request.GET.get("page"))
    if page_param is not None:
        redirect_params["page"] = str(page_param)
    redirect_query = urlencode(redirect_params)

    if request.method == "POST":
        redirect_url = reverse("dashboard_inquiries")
        if redirect_query:
            redirect_url = f"{redirect_url}?{redirect_query}"

        inquiry_id = _parse_positive_int(request.POST.get("inquiry"))
        if inquiry_id is None:
            messages.error(request, "Invalid inquiry ID.")
            return redirect(redirect_url)

        inquiry = get_object_or_404(ContactInquiry, pk=inquiry_id)
        action = request.POST.get("action")
        if action == "toggle":
            inquiry.is_resolved = not inquiry.is_resolved
            inquiry.save(update_fields=("is_resolved", "updated_at"))
            if inquiry.is_resolved:
                messages.success(request, "Inquiry marked as resolved.")
            else:
                messages.success(request, "Inquiry reopened.")
        elif action == "delete":
            inquiry.delete()
            messages.success(request, "Inquiry deleted.")
        else:
            messages.error(request, "Invalid action.")
        return redirect(redirect_url)

    counts = ContactInquiry.objects.aggregate(
        total=Count("id"),
        open=Count("id", filter=Q(is_resolved=False)),
        resolved=Count("id", filter=Q(is_resolved=True)),
    )
    status_key = active_filters.get("status", "")
    if status_key == "open":
        matching_count = counts["open"]
    elif status_key == "resolved":
        matching_count = counts["resolved"]
    else:
        matching_count = counts["total"]

    paginator = Paginator(inquiries, 20)
    paginator.__dict__["count"] = matching_count
    page_obj = paginator.get_page(request.GET.get("page"))

    return render(request, "dashboard/inquiries.html", {
        **cafe_context(),
        "inquiries": page_obj,
        "page_obj": page_obj,
        "status_filter": status_key,
        "filter_query": filter_query,
        "redirect_query": redirect_query,
        "open_count": counts["open"],
        "resolved_count": counts["resolved"],
        "total_count": counts["total"],
    })


@staff_only
def dashboard_settings(request):
    # Always load directly from DB so edits see fresh state (post_save invalidates cache).
    cafe = CafeSettings.objects.get_or_create(pk=1)[0]
    if request.method == "POST":
        form = CafeSettingsForm(request.POST, request.FILES, instance=cafe)
        if form.is_valid():
            form.save()
            messages.success(request, "Cafe settings saved.")
            return redirect("dashboard_settings")
    else:
        form = CafeSettingsForm(instance=cafe)
    return render(request, "dashboard/settings.html", {"cafe": cafe, "form": form})

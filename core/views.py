from django.conf import settings
from django.http import JsonResponse
from django.contrib.auth.decorators import user_passes_test
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import CafeSettings
from .forms import (
    AnnouncementForm,
    CafeSettingsForm,
    CafeTableForm,
    CategoryForm,
    MenuItemForm,
    OfferForm,
    ReservationCreateForm,
)
from menu.models import Category, MenuItem
from offers.models import Offer
from announcements.models import Announcement
from reservations.models import CafeTable, Reservation


def health_check(request):
    return JsonResponse({
        "status": "ok",
        "message": "Cafe backend is running",
    })


class CafeAPIView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request):
        cafe = CafeSettings.load()
        logo = request.build_absolute_uri(cafe.logo.url) if cafe.logo else None
        return Response({
            "name": cafe.name,
            "description": cafe.description,
            "address": cafe.address,
            "phone": cafe.phone,
            "email": cafe.email,
            "opening_time": cafe.opening_time,
            "closing_time": cafe.closing_time,
            "is_open": cafe.is_open,
            "reservation_duration_minutes": cafe.reservation_duration_minutes,
            "logo": logo,
            "map_embed_url": cafe.map_embed_url,
        })


class AdminCafeAPIView(APIView):
    permission_classes = (IsAdminUser,)

    def get(self, request):
        return CafeAPIView().get(request)

    def put(self, request):
        cafe = CafeSettings.load()
        allowed = (
            "name", "description", "address", "phone", "email",
            "opening_time", "closing_time", "is_open",
            "reservation_duration_minutes", "map_embed_url",
        )
        for field in allowed:
            if field in request.data:
                setattr(cafe, field, request.data[field])
        if "logo" in request.FILES:
            cafe.logo = request.FILES["logo"]
        try:
            cafe.full_clean()
            cafe.save()
        except Exception as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response({"detail": "Cafe settings updated."})


staff_only = user_passes_test(lambda user: user.is_active and user.is_staff)


def cafe_context():
    return {"cafe": CafeSettings.load()}


def home(request):
    context = cafe_context()
    context.update({
        "featured_items": MenuItem.objects.select_related("category").filter(is_available=True, is_featured=True)[:8],
        "offers": Offer.objects.filter(is_active=True, start_date__lte=timezone.localdate(), expiry_date__gte=timezone.localdate())[:6],
        "announcements": Announcement.objects.filter(is_active=True, publish_at__lte=timezone.now(), expiry_at__gt=timezone.now())[:5],
    })
    return render(request, "customer/home.html", context)


def about(request):
    return render(request, "customer/about.html", cafe_context())


def menu(request):
    context = cafe_context()
    category_id = request.GET.get("category")
    categories = Category.objects.filter(is_active=True)
    items = MenuItem.objects.select_related("category").filter(category__is_active=True)
    if category_id:
        items = items.filter(category_id=category_id)
    context.update({"categories": categories, "items": items})
    return render(request, "customer/menu.html", context)


def offers(request):
    today = timezone.localdate()
    context = cafe_context()
    context["offers"] = Offer.objects.filter(is_active=True, start_date__lte=today, expiry_date__gte=today)
    return render(request, "customer/offers.html", context)


def announcements(request):
    now = timezone.now()
    context = cafe_context()
    context["announcements"] = Announcement.objects.filter(is_active=True, publish_at__lte=now, expiry_at__gt=now)
    return render(request, "customer/announcements.html", context)


def contact(request):
    return render(request, "customer/contact.html", cafe_context())


def reservation(request):
    context = cafe_context()
    if request.method == "POST":
        form = ReservationCreateForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            cafe = context["cafe"]
            if data["booking_date"] < timezone.localdate():
                form.add_error("booking_date", "Past-date reservations are not allowed.")
            elif not cafe.is_open:
                form.add_error(None, "The cafe is not accepting reservations.")
            else:
                from datetime import datetime, timedelta
                from django.db import OperationalError, transaction

                end_datetime = datetime.combine(data["booking_date"], data["booking_time"]) + timedelta(minutes=cafe.reservation_duration_minutes)
                end_time = end_datetime.time()
                if data["booking_time"] < cafe.opening_time or end_time > cafe.closing_time:
                    form.add_error("booking_time", "Booking must fall within opening hours.")
                else:
                    try:
                        with transaction.atomic():
                            table = None
                            for candidate in CafeTable.objects.select_for_update().filter(is_active=True, capacity__gte=data["number_of_guests"]).order_by("capacity", "table_number"):
                                conflicts = Reservation.objects.filter(
                                    table=candidate,
                                    booking_date=data["booking_date"],
                                    status__in=[Reservation.Status.PENDING, Reservation.Status.CONFIRMED],
                                )
                                has_conflict = any(
                                    data["booking_time"] < item.end_time and end_time > item.booking_time
                                    for item in conflicts
                                )
                                if not has_conflict:
                                    table = candidate
                                    break
                            if table is None:
                                form.add_error(None, "No table is available for that date and time.")
                            else:
                                reservation = form.save(commit=False)
                                reservation.table = table
                                reservation.end_time = end_time
                                reservation.status = Reservation.Status.PENDING
                                reservation.save()
                                context["reservation"] = reservation
                    except OperationalError:
                        form.add_error(None, "The booking system is busy. Please retry.")
    else:
        form = ReservationCreateForm()
    context["form"] = form
    return render(request, "customer/reservation.html", context)


def booking_status(request):
    reservation = None
    if request.method == "POST":
        reference = request.POST.get("reference", "").strip().upper()
        phone = request.POST.get("phone", "").strip()
        reservation = Reservation.objects.filter(booking_reference=reference, phone=phone).select_related("table").first()
        if reservation is None:
            messages.error(request, "No reservation matched that reference and phone number.")
    return render(request, "customer/booking_status.html", {**cafe_context(), "reservation": reservation})


@staff_only
def dashboard(request):
    today = timezone.localdate()
    context = cafe_context()
    context.update({
        "total_reservations": Reservation.objects.count(),
        "pending_reservations": Reservation.objects.filter(status=Reservation.Status.PENDING).count(),
        "confirmed_reservations": Reservation.objects.filter(status=Reservation.Status.CONFIRMED).count(),
        "total_menu_items": MenuItem.objects.count(),
        "active_offers": Offer.objects.filter(is_active=True, start_date__lte=today, expiry_date__gte=today).count(),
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
            except Exception:
                messages.error(request, f"{title} could not be deleted because it is in use.")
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
def dashboard_menu(request, object_id=None):
    if request.method == "POST" and not request.POST.get("delete") and object_id is None:
        pass
    if object_id is None:
        if request.method == "POST":
            form = MenuItemForm(request.POST, request.FILES)
            if form.is_valid():
                form.save()
                messages.success(request, "Menu item saved.")
                return redirect("dashboard_menu")
        else:
            form = MenuItemForm()
        return render(request, "dashboard/menu.html", {**cafe_context(), "form": form, "items": MenuItem.objects.select_related("category").all()})
    return _dashboard_crud(request, MenuItem, MenuItemForm, "dashboard/form.html", "dashboard_menu", "Menu item", object_id)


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


@staff_only
def dashboard_reservations(request):
    reservations = Reservation.objects.select_related("table").all()
    date = request.GET.get("date")
    status = request.GET.get("status")
    if date:
        reservations = reservations.filter(booking_date=date)
    if status:
        reservations = reservations.filter(status=status)
    if request.method == "POST":
        reservation = get_object_or_404(Reservation, pk=request.POST.get("reservation"))
        new_status = request.POST.get("status")
        if new_status in {choice.value for choice in Reservation.Status}:
            reservation.status = new_status
            reservation.save(update_fields=("status", "updated_at"))
            messages.success(request, "Reservation status updated.")
        return redirect("dashboard_reservations")
    return render(request, "dashboard/reservations.html", {
        **cafe_context(),
        "reservations": reservations,
        "statuses": Reservation.Status.choices,
    })


@staff_only
def dashboard_settings(request):
    cafe = CafeSettings.load()
    if request.method == "POST":
        form = CafeSettingsForm(request.POST, request.FILES, instance=cafe)
        if form.is_valid():
            form.save()
            messages.success(request, "Cafe settings saved.")
            return redirect("dashboard_settings")
    else:
        form = CafeSettingsForm(instance=cafe)
    return render(request, "dashboard/settings.html", {**cafe_context(), "form": form})

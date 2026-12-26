from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from .views import (
    about,
    announcements,
    booking_status,
    contact,
    dashboard,
    dashboard_announcements,
    dashboard_menu,
    dashboard_offers,
    dashboard_reservations,
    dashboard_settings,
    dashboard_tables,
    home,
    menu,
    offers,
    reservation,
)

urlpatterns = [
    path("", home, name="home"),
    path("about/", about, name="about"),
    path("menu/", menu, name="menu"),
    path("offers/", offers, name="offers"),
    path("announcements/", announcements, name="announcements"),
    path("reservation/", reservation, name="reservation"),
    path("booking-status/", booking_status, name="booking_status"),
    path("contact/", contact, name="contact"),
    path("dashboard/login/", LoginView.as_view(template_name="dashboard/login.html"), name="dashboard_login"),
    path("dashboard/logout/", LogoutView.as_view(), name="dashboard_logout"),
    path("dashboard/", dashboard, name="dashboard"),
    path("dashboard/menu/", dashboard_menu, name="dashboard_menu"),
    path("dashboard/menu/<int:object_id>/", dashboard_menu, name="dashboard_menu_edit"),
    path("dashboard/offers/", dashboard_offers, name="dashboard_offers"),
    path("dashboard/offers/<int:object_id>/", dashboard_offers, name="dashboard_offer_edit"),
    path("dashboard/announcements/", dashboard_announcements, name="dashboard_announcements"),
    path("dashboard/announcements/<int:object_id>/", dashboard_announcements, name="dashboard_announcement_edit"),
    path("dashboard/tables/", dashboard_tables, name="dashboard_tables"),
    path("dashboard/tables/<int:object_id>/", dashboard_tables, name="dashboard_table_edit"),
    path("dashboard/reservations/", dashboard_reservations, name="dashboard_reservations"),
    path("dashboard/settings/", dashboard_settings, name="dashboard_settings"),
]

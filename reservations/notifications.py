import logging
from typing import Literal

from django.conf import settings
from django.core.mail import send_mail

from core.models import CafeSettings

logger = logging.getLogger(__name__)

NotificationEvent = Literal[
    "created",
    "confirmed",
    "rejected",
    "cancelled",
    "completed",
]

_OWNER_EVENTS = {"created", "cancelled"}

_EVENT_LABELS = {
    "created": "Reservation Received",
    "confirmed": "Reservation Confirmed",
    "rejected": "Reservation Rejected",
    "cancelled": "Reservation Cancelled",
    "completed": "Reservation Completed",
}


def _owner_recipients(cafe: CafeSettings) -> list[str]:
    primary = (getattr(settings, "CAFE_NOTIFICATION_EMAIL", "") or "").strip()
    fallback = (getattr(cafe, "email", "") or "").strip()
    candidate = primary or fallback
    if not candidate:
        return []
    return [candidate]


def _format_reservation_details(reservation, cafe: CafeSettings) -> str:
    start_str = reservation.booking_time.strftime("%H:%M") if reservation.booking_time else ""
    end_str = reservation.end_time.strftime("%H:%M") if reservation.end_time else ""
    table_label = reservation.table.table_number if reservation.table_id else "TBD"
    return (
        f"Cafe: {cafe.name}\n"
        f"Reference: {reservation.booking_reference}\n"
        f"Status: {reservation.get_status_display()}\n"
        f"Date: {reservation.booking_date}\n"
        f"Time: {start_str}–{end_str}\n"
        f"Table: {table_label}\n"
        f"Guests: {reservation.number_of_guests}\n"
        f"Guest Name: {reservation.customer_name}\n"
    )


def _clean_subject(value: str) -> str:
    return " ".join(str(value).splitlines()).strip()


def send_reservation_notification(
    reservation,
    event: NotificationEvent,
) -> bool:
    cafe = CafeSettings.load()
    event_label = _EVENT_LABELS.get(event, event.title())
    details = _format_reservation_details(reservation, cafe)
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@example.com")
    all_succeeded = True

    customer_email = (reservation.email or "").strip()
    if customer_email:
        customer_subject = _clean_subject(f"[{cafe.name}] {event_label} ({reservation.booking_reference})")
        customer_body = (
            f"Hello {reservation.customer_name},\n\n"
            f"Your reservation status update: {event_label}.\n\n"
            f"{details}\n"
            f"Thank you,\n{cafe.name}\n"
        )
        try:
            send_mail(
                subject=customer_subject,
                message=customer_body,
                from_email=from_email,
                recipient_list=[customer_email],
                fail_silently=False,
            )
        except Exception:
            logger.error(
                "Failed to send reservation email",
                extra={
                    "booking_reference": reservation.booking_reference,
                    "event": event,
                    "recipient_type": "customer",
                },
                exc_info=True,
            )
            all_succeeded = False

    if event in _OWNER_EVENTS:
        owner_recipients = _owner_recipients(cafe)
        if owner_recipients:
            owner_subject = _clean_subject(f"[{cafe.name}] Owner Notice: {event_label} ({reservation.booking_reference})")
            owner_body = (
                f"Reservation event: {event_label}\n\n"
                f"{details}"
                f"Email: {reservation.email}\n"
                f"Phone: {reservation.phone}\n"
            )
            try:
                send_mail(
                    subject=owner_subject,
                    message=owner_body,
                    from_email=from_email,
                    recipient_list=owner_recipients,
                    fail_silently=False,
                )
            except Exception:
                logger.error(
                    "Failed to send reservation email",
                    extra={
                        "booking_reference": reservation.booking_reference,
                        "event": event,
                        "recipient_type": "owner",
                    },
                    exc_info=True,
                )
                all_succeeded = False

    return all_succeeded


def send_contact_inquiry_notification(inquiry) -> bool:
    cafe = CafeSettings.load()
    owner_recipients = _owner_recipients(cafe)
    if not owner_recipients:
        logger.info(
            "Skipping contact inquiry email: no owner notification email configured",
            extra={"inquiry_id": inquiry.pk},
        )
        return False

    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@example.com")
    subject = _clean_subject(f"[{cafe.name}] New Contact Inquiry: {inquiry.subject}")
    body = (
        f"New contact inquiry received for {cafe.name}.\n\n"
        f"Name: {inquiry.name}\n"
        f"Email: {inquiry.email}\n"
        f"Phone: {inquiry.phone or 'Not provided'}\n"
        f"Subject: {inquiry.subject}\n\n"
        f"Message:\n{inquiry.message}\n"
    )
    try:
        send_mail(
            subject=subject,
            message=body,
            from_email=from_email,
            recipient_list=owner_recipients,
            fail_silently=False,
        )
    except Exception:
        logger.error(
            "Failed to send contact inquiry email",
            extra={"inquiry_id": inquiry.pk},
            exc_info=True,
        )
        return False
    return True

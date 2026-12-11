
from django.core.mail import EmailMessage
from django.utils import timezone
from io import BytesIO

import qrcode

from django.http import HttpResponse
from django.shortcuts import get_object_or_404

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Image,
    Table,
    TableStyle,
)

from movies.models import Booking, Ticket
from payments.models import Payment
from django.conf import settings
from django.urls import reverse


def generate_ticket_pdf(booking_id, user):

    # 1. Get the confirmed booking belonging to the logged-in user
    booking = get_object_or_404(
        Booking,
        id=booking_id,
        user=user,
        status="booked"
    )

    # 2. Get the ticket created for this booking
    ticket = get_object_or_404(
        Ticket,
        booking=booking
    )

    # 3. Find the successful payment for this reservation batch
    payment = Payment.objects.filter(
        status="success",
        booking__user=booking.user,
        booking__movie=booking.movie,
        booking__theater=booking.theater,
        booking__reserved_at=booking.reserved_at
    ).order_by("-created_at").first()

    if not payment:
        raise ValueError("Successful payment record not found.")

    # 4. Calculate the individual ticket amount
    total_seats = Booking.objects.filter(
        user=booking.user,
        movie=booking.movie,
        theater=booking.theater,
        reserved_at=booking.reserved_at,
        status="booked"
    ).count()

    if total_seats == 0:
        raise ValueError("No confirmed bookings found.")

    amount_per_ticket = payment.amount / total_seats

    # 5. Generate QR code
    verification_path = reverse(
        "verify_ticket",
        kwargs={"ticket_code": ticket.ticket_code}
    )

    qr_data = f"{settings.SITE_URL.rstrip('/')}{verification_path}"

    qr = qrcode.make(qr_data)

    qr_buffer = BytesIO()
    qr.save(qr_buffer, format="PNG")
    qr_buffer.seek(0)

    # 6. Prepare PDF in memory
    pdf_buffer = BytesIO()

    document = SimpleDocTemplate(
        pdf_buffer,
        pagesize=A4,
        rightMargin=20 * mm,
        leftMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "TicketTitle",
        parent=styles["Title"],
        textColor=colors.HexColor("#202060"),
        fontSize=22,
        spaceAfter=15
    )

    story = []

    story.append(
        Paragraph("BOOKMYSEAT - E-TICKET", title_style)
    )

    story.append(Spacer(1, 10))

    # 7. Ticket details
    ticket_details = [
        ["Ticket Code", str(ticket.ticket_code)],
        ["Booking ID", str(booking.id)],
        ["Movie", booking.movie.name],
        ["Theater", booking.theater.name],
        [
            "Showtime",
            booking.theater.time.strftime("%d %B %Y, %I:%M %p")
        ],
        ["Seat Number", booking.seat.seat_number],
        [
            "Transaction ID",
            payment.razorpay_payment_id or "N/A"
        ],
        [
            "Amount Paid",
            f"Rs. {amount_per_ticket:.2f}"
        ],
        ["Booking Status", booking.status.upper()],
    ]

    details_table = Table(
        ticket_details,
        colWidths=[45 * mm, 110 * mm]
    )

    details_table.setStyle(TableStyle([
        (
            "BACKGROUND",
            (0, 0),
            (0, -1),
            colors.HexColor("#E8E8F5")
        ),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.black),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("PADDING", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))

    story.append(details_table)
    story.append(Spacer(1, 20))

    story.append(
        Paragraph(
            "Scan this QR code for ticket details:",
            styles["Normal"]
        )
    )

    story.append(Spacer(1, 10))

    qr_image = Image(
        qr_buffer,
        width=45 * mm,
        height=45 * mm
    )

    story.append(qr_image)
    story.append(Spacer(1, 20))

    story.append(
        Paragraph(
            "Please show this ticket at the theater entrance.",
            styles["Normal"]
        )
    )

    # 8. Build PDF
    document.build(story)

    # 9. Return downloadable PDF response
    pdf_buffer.seek(0)

    response = HttpResponse(
        pdf_buffer.getvalue(),
        content_type="application/pdf"
    )

    response["Content-Disposition"] = (
        f'attachment; filename="BookMySeat_Ticket_{booking.id}.pdf"'
    )

    return response


def send_booking_confirmation_email(booking_id):

    # 1. Find the confirmed booking
    booking = Booking.objects.select_related(
        "user",
        "movie",
        "theater",
        "seat"
    ).filter(
        id=booking_id,
        status="booked"
    ).first()

    if not booking:
        return False

    # 2. Find all seats belonging to the same booking batch
    bookings = Booking.objects.filter(
        user=booking.user,
        movie=booking.movie,
        theater=booking.theater,
        reserved_at=booking.reserved_at,
        status="booked"
    ).order_by("id")

    # 3. Get all generated tickets
    tickets = list(
        Ticket.objects.filter(
            booking__in=bookings
        ).select_related("booking")
    )

    if not tickets:
        return False

    # 4. Prevent duplicate confirmation emails
    if any(ticket.email_status == "sent" for ticket in tickets):
        return False

    # 5. Check customer email
    if not booking.user.email:

        error = "Customer email address is missing."

        for ticket in tickets:
            ticket.email_status = "failed"
            ticket.email_attempts += 1
            ticket.email_error = error

            ticket.save(update_fields=[
                "email_status",
                "email_attempts",
                "email_error"
            ])

        return False

    # 6. Generate all ticket PDFs before sending
    attachments = []

    try:

        for ticket in tickets:

            pdf_response = generate_ticket_pdf(
                ticket.booking_id,
                booking.user
            )

            attachments.append((
                f"BookMySeat_Ticket_{ticket.booking_id}.pdf",
                pdf_response.content,
                "application/pdf"
            ))

        # 7. Record this sending attempt
        for ticket in tickets:
            ticket.email_attempts += 1

            ticket.save(update_fields=[
                "email_attempts"
            ])

        # 8. Prepare confirmation email
        email = EmailMessage(
            subject="BookMySeat - Booking Confirmation",
            body=(
                f"Hello {booking.user.username},\n\n"
                "Your movie booking has been confirmed!\n\n"
                f"Movie: {booking.movie.name}\n"
                f"Theater: {booking.theater.name}\n"
                f"Number of seats: {len(tickets)}\n\n"
                "Your PDF tickets are attached. "
                "Please show them at the theater entrance.\n\n"
                "Thank you for booking with BookMySeat!"
            ),
            from_email=None,
            to=[booking.user.email]
        )

        # 9. Attach all ticket PDFs
        for filename, content, content_type in attachments:

            email.attach(
                filename,
                content,
                content_type
            )

        # 10. Send email
        sent_count = email.send(fail_silently=False)

        if sent_count != 1:
            raise RuntimeError("Email could not be sent.")

        # 11. Mark all tickets as successfully emailed
        for ticket in tickets:

            ticket.email_status = "sent"
            ticket.email_sent_at = timezone.now()
            ticket.email_error = None

            ticket.save(update_fields=[
                "email_status",
                "email_sent_at",
                "email_error"
            ])

        return True

    except Exception as error:

        # 12. Record the failure for later retry
        for ticket in tickets:

            ticket.email_status = "failed"
            ticket.email_error = str(error)[:2000]

            ticket.save(update_fields=[
                "email_status",
                "email_error"
            ])


def send_booking_cancellation_email(booking_ids):
    """
    Send one cancellation email for a cancelled booking batch.
    """
    bookings = list(
        Booking.objects.select_related(
            "user", "movie", "theater", "seat"
        ).filter(
            id__in=booking_ids,
            status="cancelled"
        ).order_by("id")
    )

    if not bookings:
        return False

    booking = bookings[0]
    user = booking.user

    if not user.email:
        return False

    # Ensure all bookings belong to the same customer and batch.
    if any(item.user_id != user.id for item in bookings):
        return False

    if any(
        item.movie_id != booking.movie_id
        or item.theater_id != booking.theater_id
        for item in bookings
    ):
        return False

    seat_numbers = ", ".join(
        item.seat.seat_number for item in bookings
    )

    email = EmailMessage(
        subject="BookMySeat - Booking Cancellation",
        body=(
            f"Hello {user.username},\n\n"
            "Your booking has been cancelled successfully.\n\n"
            f"Movie: {booking.movie.name}\n"
            f"Theater: {booking.theater.name}\n"
            f"Showtime: {booking.theater.time.strftime('%d %B %Y, %I:%M %p')}\n"
            f"Cancelled seats: {seat_numbers}\n"
            f"Number of seats: {len(bookings)}\n\n"
            "Your refund has been processed successfully.\n"
            "Thank you for using BookMySeat."
        ),
        from_email=None,
        to=[user.email]
    )

    try:
        return email.send(fail_silently=False) == 1
    except Exception:
        return False


def send_refund_status_email(refund_id, expected_status=None):
    """
    Notify the customer when a refund is processed or failed.
    """
    from payments.models import Refund

    refund = Refund.objects.select_related(
        "payment__booking__user",
        "payment__booking__movie",
        "payment__booking__theater"
    ).filter(pk=refund_id).first()

    if not refund:
        return False

    if refund.status not in ("processed", "failed"):
        return False

    if expected_status and refund.status != expected_status:
        return False

    booking = refund.payment.booking
    user = booking.user

    if not user.email:
        return False

    if refund.status == "processed":
        subject = "BookMySeat - Refund Successful"
        message = (
            "Your refund has been processed successfully."
        )
    else:
        subject = "BookMySeat - Refund Failed"
        message = (
            "Unfortunately, your refund could not be processed. "
            "Please contact BookMySeat support for assistance."
        )

    email = EmailMessage(
        subject=subject,
        body=(
            f"Hello {user.username},\n\n"
            f"{message}\n\n"
            f"Movie: {booking.movie.name}\n"
            f"Theater: {booking.theater.name}\n"
            f"Booking ID: {booking.id}\n"
            f"Refund amount: Rs. {refund.amount:.2f}\n"
            f"Refund reference: {refund.razorpay_refund_id or 'Pending'}\n\n"
            "Thank you for using BookMySeat."
        ),
        from_email=None,
        to=[user.email]
    )

    try:
        return email.send(fail_silently=False) == 1
    except Exception:
        return False


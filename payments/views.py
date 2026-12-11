
from decimal import Decimal

import razorpay

from django.conf import settings
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth.decorators import login_required

from movies.models import Booking, Ticket
from movies.services.ticket_service import send_booking_confirmation_email
from payments.models import Payment


TICKET_PRICE = Decimal("250.00")


@login_required
def create_payment(request):

    if request.method != "POST":
        return JsonResponse({
            "status": "error",
            "message": "POST request required"
        }, status=405)

    # Get the user's active reserved bookings
    bookings = Booking.objects.filter(
        user=request.user,
        status="reserved",
        expires_at__gt=timezone.now()
    ).order_by("id")

    if not bookings.exists():
        return JsonResponse({
            "status": "error",
            "message": "No active reserved seats found."
        }, status=400)

    # Ensure all seats belong to the same movie and theater
    first_booking = bookings.first()

    bookings = bookings.filter(
        movie=first_booking.movie,
        theater=first_booking.theater,
        reserved_at=first_booking.reserved_at
    )

    seat_count = bookings.count()

    total_amount = TICKET_PRICE * seat_count
    amount_in_paise = int(total_amount * 100)

    client = razorpay.Client(
        auth=(
            settings.RAZORPAY_KEY_ID,
            settings.RAZORPAY_KEY_SECRET
        )
    )

    try:

        order = client.order.create({
            "amount": amount_in_paise,
            "currency": "INR",
            "payment_capture": 1
        })

        Payment.objects.create(
            user=request.user,
            booking=first_booking,
            amount=total_amount,
            razorpay_order_id=order["id"],
            status="pending"
        )

        return JsonResponse({
            "status": "success",
            "order_id": order["id"],
            "amount": amount_in_paise,
            "currency": "INR",
            "key": settings.RAZORPAY_KEY_ID,
            "booking_id": first_booking.id,
            "seat_count": seat_count
        })

    except Exception:
        return JsonResponse({
            "status": "error",
            "message": "Unable to create payment order."
        }, status=500)


@csrf_exempt
def verify_payment(request):

    if request.method != "POST":
        return JsonResponse({
            "status": "error",
            "message": "POST request required"
        }, status=405)

    if not request.user.is_authenticated:
        return JsonResponse({
            "status": "error",
            "message": "Please log in."
        }, status=401)

    payment_id = request.POST.get("razorpay_payment_id")
    order_id = request.POST.get("razorpay_order_id")
    signature = request.POST.get("razorpay_signature")

    if not payment_id or not order_id or not signature:
        return JsonResponse({
            "status": "error",
            "message": "Payment details are missing."
        }, status=400)

    client = razorpay.Client(
        auth=(
            settings.RAZORPAY_KEY_ID,
            settings.RAZORPAY_KEY_SECRET
        )
    )

    try:

        client.utility.verify_payment_signature({
            "razorpay_payment_id": payment_id,
            "razorpay_order_id": order_id,
            "razorpay_signature": signature
        })

        razorpay_payment = client.payment.fetch(payment_id)

        if razorpay_payment.get("status") != "captured":
            return JsonResponse({
                "status": "error",
                "message": "Payment not captured."
            }, status=400)

        with transaction.atomic():

            payment = Payment.objects.select_for_update().get(
                razorpay_order_id=order_id,
                user=request.user
            )

            if payment.status == "success":
                if payment.razorpay_payment_id == payment_id:
                    return JsonResponse({
                        "status": "success",
                        "message": "Payment already verified."
                    })

                return JsonResponse({
                    "status": "error",
                    "message": "Payment already processed."
                }, status=409)

            if payment.status != "pending":
                return JsonResponse({
                    "status": "error",
                    "message": "Payment is not pending."
                }, status=400)

            if (
                razorpay_payment.get("order_id") != order_id
                or razorpay_payment.get("currency") != "INR"
                or int(razorpay_payment.get("amount", 0))
                != int(payment.amount * 100)
            ):
                return JsonResponse({
                    "status": "error",
                    "message": "Payment amount mismatch."
                }, status=400)

            booking = payment.booking

            bookings = Booking.objects.select_for_update().filter(
                user=booking.user,
                movie=booking.movie,
                theater=booking.theater,
                reserved_at=booking.reserved_at
            )

            if not bookings.exists() or bookings.exclude(
                status="reserved"
            ).exists():
                return JsonResponse({
                    "status": "error",
                    "message": "Reservation is no longer valid."
                }, status=409)

            if bookings.filter(
                expires_at__lte=timezone.now()
            ).exists():
                return JsonResponse({
                    "status": "error",
                    "message": "Reservation expired."
                }, status=409)

            if bookings.count() * int(TICKET_PRICE * 100) != int(
                payment.amount * 100
            ):
                return JsonResponse({
                    "status": "error",
                    "message": "Booking amount mismatch."
                }, status=400)

            payment.razorpay_payment_id = payment_id
            payment.razorpay_signature = signature
            payment.status = "success"
            payment.error_message = None
            payment.save()

            bookings.update(
                status="booked",
                booked_at=timezone.now()
            )

            for confirmed_booking in bookings:
                Ticket.objects.get_or_create(
                    booking=confirmed_booking
                )

            booking_id = booking.id

            transaction.on_commit(
                lambda: send_booking_confirmation_email(
                    booking_id
                )
            )

        return JsonResponse({
            "status": "success",
            "message": "Payment successful. Booking confirmed!"
        })

    except Payment.DoesNotExist:
        return JsonResponse({
            "status": "error",
            "message": "Payment record not found."
        }, status=404)

    except razorpay.errors.SignatureVerificationError:
        return JsonResponse({
            "status": "failed",
            "message": "Payment verification failed."
        }, status=400)

    except Exception:
        return JsonResponse({
            "status": "error",
            "message": "Payment verification error."
        }, status=500)

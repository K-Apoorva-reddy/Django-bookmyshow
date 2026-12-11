from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.http import JsonResponse, HttpResponse
from django.db import transaction
from django.db.models import Avg, Count, F, Q, Sum
from django.db.models.functions import (
    TruncDay,
    TruncWeek,
    TruncMonth,
    TruncYear,
    ExtractHour,
)
from django.utils import timezone
from django.conf import settings
from django.contrib import messages
from datetime import datetime, time, timedelta
from urllib.parse import urlparse
import csv
import json
import razorpay
from django.utils import timezone

import uuid
from .models import (
    Movie,
    Genre,
    Language,
    Theater,
    Seat,
    Booking,
    Ticket,
    Review,
    ReviewReport,
)
from payments.models import Payment, Refund
from payments.refund_service import issue_refund
from django.core.paginator import Paginator
from django.utils.dateparse import parse_date
from .services.ticket_service import (
    generate_ticket_pdf,
    send_booking_confirmation_email,
    send_booking_cancellation_email,
)
# =========================================================
# MOVIE LIST - SEARCH AND FILTERS
# =========================================================

def movie_list(request):

    # STEP 1: Read filters
    search_query = request.GET.get("search", "").strip()
    selected_genre = request.GET.get("genre", "").strip()
    selected_language = request.GET.get("language", "").strip()
    selected_rating = request.GET.get("rating", "").strip()
    sort_by = request.GET.get("sort", "name")

    selected_city = request.GET.get("city", "").strip()
    selected_theater = request.GET.get("theater", "").strip()
    selected_date = request.GET.get("show_date", "").strip()
    selected_time = request.GET.get("show_time", "").strip()

    # STEP 2: Base movie queryset
    movies = Movie.objects.all().prefetch_related(
        "genres",
        "languages"
    )

    # STEP 3: Existing filters
    if search_query:
        movies = movies.filter(name__icontains=search_query)

    if selected_genre.isdigit():
        movies = movies.filter(genres__id=int(selected_genre))

    if selected_language.isdigit():
        movies = movies.filter(languages__id=int(selected_language))

    if selected_rating in ["2", "3", "4", "5"]:
        movies = movies.filter(rating__gte=int(selected_rating))

    # STEP 4: Match all show filters against the same theater
    matching_theaters = Theater.objects.all()

    if selected_city:
        matching_theaters = matching_theaters.filter(
            city__iexact=selected_city
        )

    if selected_theater.isdigit():
        matching_theaters = matching_theaters.filter(
            id=int(selected_theater)
        )

    if selected_date:
        parsed_date = parse_date(selected_date)

        if parsed_date:
            matching_theaters = matching_theaters.filter(
                time__date=parsed_date
            )
        else:
            matching_theaters = matching_theaters.none()

    # STEP 5: Show time filter
    if selected_time == "morning":
        matching_theaters = matching_theaters.filter(
            time__hour__gte=6,
            time__hour__lt=12
        )

    elif selected_time == "afternoon":
        matching_theaters = matching_theaters.filter(
            time__hour__gte=12,
            time__hour__lt=17
        )

    elif selected_time == "evening":
        matching_theaters = matching_theaters.filter(
            time__hour__gte=17,
            time__hour__lt=22
        )

    elif selected_time == "night":
        from django.db.models import Q

        matching_theaters = matching_theaters.filter(
            Q(time__hour__gte=22) |
            Q(time__hour__lt=6)
        )

    # Apply matching show filters to movies
    if (
        selected_city or selected_theater.isdigit()
        or selected_date or selected_time
    ):
        movies = movies.filter(
            theaters__in=matching_theaters
        )

    movies = movies.distinct()

    # STEP 6: Sorting
    allowed_sorting = {
        "name": "name",
        "rating": "-rating",
        "release_date": "-release_date",
        "oldest": "release_date",
    }

    movies = movies.order_by(
        allowed_sorting.get(sort_by, "name"),
        "id"
    )

    # STEP 7: Pagination
    paginator = Paginator(movies, 12)
    movies_page = paginator.get_page(
        request.GET.get("page")
    )

    # STEP 8: Dropdown options
    genres = Genre.objects.all().order_by("name")
    languages = Language.objects.all().order_by("name")

    cities = (
        Theater.objects.exclude(city="")
        .exclude(city__isnull=True)
        .values_list("city", flat=True)
        .distinct()
        .order_by("city")
    )

    theaters = Theater.objects.all().order_by("name")

    if selected_city:
        theaters = theaters.filter(city__iexact=selected_city)

    # STEP 9: Trending movies
    trending_movies = (
        Movie.objects.annotate(
            booking_count=Count("bookings")
        )
        .order_by("-booking_count", "-id")[:5]
    )


        # STEP 10: Recently released
    recently_released = (
        Movie.objects.filter(release_date__isnull=False)
        .order_by("-release_date")[:5]
    )

    # STEP 10A: Coming Soon movies
    coming_soon = (
        Movie.objects.filter(
            release_date__gt=timezone.localdate()
        )
        .order_by("release_date")[:8]
    )

    # STEP 11: Popular movies
    popular_movies = (
        Booking.objects.filter(status="booked")
        .values("movie__name")
        .annotate(total=Count("id"))
        .order_by("-total")[:5]
    )

    # STEP 12: Popular theaters
    popular_theaters = (
        Booking.objects.filter(status="booked")
        .values("theater__name")
        .annotate(total=Count("id"))
        .order_by("-total")[:5]
    )

    # STEP 13: Personalized recommendations
    recommended_movies = Movie.objects.none()

    if request.user.is_authenticated:
        watched_movie_ids = Booking.objects.filter(
            user=request.user,
            status="booked"
        ).values_list("movie_id", flat=True)

        watched_genre_ids = Movie.objects.filter(
            id__in=watched_movie_ids
        ).values_list("genres__id", flat=True)

        recommended_movies = (
            Movie.objects.filter(
                genres__id__in=watched_genre_ids
            )
            .exclude(id__in=watched_movie_ids)
            .annotate(booking_count=Count("bookings"))
            .order_by("-booking_count", "-id")
            .distinct()[:5]
        )

    # STEP 14: Context
    context = {
        "movies": movies_page,
        "page_obj": movies_page,
        "paginator": paginator,

        "trending_movies": trending_movies,
        "recently_released": recently_released,
        "recommended_movies": recommended_movies,

        "genres": genres,
        "languages": languages,
        "cities": cities,
        "theaters": theaters,

        "selected_genre": selected_genre,
        "selected_language": selected_language,
        "selected_rating": selected_rating,
        "search_query": search_query,
        "sort_by": sort_by,

        "selected_city": selected_city,
        "selected_theater": selected_theater,
        "selected_date": selected_date,
        "selected_time": selected_time,

        "popular_movies": list(popular_movies),
        "popular_theaters": list(popular_theaters),
    }

    return render(
        request,
        "movies/movie_list.html",
        context
    )

# =========================================================
# YOUTUBE TRAILER HELPER
# =========================================================


def get_youtube_embed_url(url):
    import re
    from urllib.parse import urlparse, parse_qs

    if not url:
        return None

    try:
        parsed_url = urlparse(url.strip())

        # Allow only HTTPS YouTube URLs
        if parsed_url.scheme != "https":
            return None

        hostname = (parsed_url.hostname or "").lower()

        video_id = None

        if hostname in ["youtube.com", "www.youtube.com", "m.youtube.com"]:
            if parsed_url.path == "/watch":
                video_id = parse_qs(parsed_url.query).get("v", [None])[0]

            elif parsed_url.path.startswith("/embed/"):
                video_id = parsed_url.path.split("/embed/")[1].split("/")[0]

            elif parsed_url.path.startswith("/shorts/"):
                video_id = parsed_url.path.split("/shorts/")[1].split("/")[0]

        elif hostname == "youtu.be":
            video_id = parsed_url.path.strip("/").split("/")[0]

        # YouTube video IDs contain exactly 11 valid characters
        if not video_id or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            return None

        return f"https://www.youtube.com/embed/{video_id}"

    except (ValueError, AttributeError, IndexError):
        return None

# =========================================================
# MOVIE DETAILS
# =========================================================

def movie_detail(request, movie_id):

    movie = get_object_or_404(
        Movie,
        id=movie_id
    )

    posters = movie.posters.all()

    reviews = movie.reviews.select_related(
        "user"
    ).all()


    display_rating = Review.objects.filter(
    movie=movie
    ).aggregate(
        average=Avg("rating")
        )["average"]
    display_rating = (
    round(display_rating, 1)
    if display_rating is not None
    else 0
    )

    verified_user_ids = set(
    Booking.objects.filter(
        movie=movie,
        status="booked",
        theater__time__lte=timezone.now(),
    ).values_list(
        "user_id",
        flat=True
    )
)

    for review in reviews:
        review.is_verified_viewer = (
            review.user_id in verified_user_ids
        )

    similar_movies = Movie.objects.filter(
        genres__in=movie.genres.all()
    ).exclude(
        id=movie.id
    ).distinct()[:5]

    if similar_movies.count() < 5:

        language_movies = Movie.objects.filter(
            languages__in=movie.languages.all()
        ).exclude(
            id=movie.id
        ).exclude(
            id__in=similar_movies.values_list(
                "id",
                flat=True
            )
        ).distinct()[:5 - similar_movies.count()]

        similar_movies = (
            list(similar_movies)
            + list(language_movies)
        )

    trailer_url = get_youtube_embed_url(
        movie.trailer_url
    )

    return render(
        request,
        "movies/movie_detail.html",
        {
            "movie": movie,
            "posters": posters,
            "reviews": reviews,
            "display_rating": display_rating,
            "trailer_url": trailer_url,
            "similar_movies": similar_movies, 
        },
    )


# =========================================================
# REVIEWS
# =========================================================

@login_required(login_url="/users/login/")
def add_review(request, movie_id):

    movie = get_object_or_404(
        Movie,
        id=movie_id
    )

    has_watched = Booking.objects.filter(
    user=request.user,
    movie=movie,
    status="booked",
    theater__time__lte=timezone.now()
).exists()

    if not has_watched:

        return render(
            request,
            "movies/movie_detail.html",
            {
                "movie": movie,
                "posters": movie.posters.all(),
                "reviews": movie.reviews.select_related(
                    "user"
                ).all(),
                "trailer_url": get_youtube_embed_url(
                    movie.trailer_url
                ),
                "review_error":
                    "You can review this movie only after watching the movie.",
            },
        )

    if request.method == "POST":

        rating = request.POST.get("rating")
        comment = request.POST.get("comment")

        if not rating or not comment:

            return render(
                request,
                "movies/movie_detail.html",
                {
                    "movie": movie,
                    "posters": movie.posters.all(),
                    "reviews": movie.reviews.select_related(
                        "user"
                    ).all(),
                    "trailer_url": get_youtube_embed_url(
                        movie.trailer_url
                    ),
                    "review_error":
                        "Rating and review are required.",
                },
            )

        try:
            rating = int(rating)

        except (TypeError, ValueError):
            rating = 0

        if rating < 1 or rating > 5:

            return render(
                request,
                "movies/movie_detail.html",
                {
                    "movie": movie,
                    "posters": movie.posters.all(),
                    "reviews": movie.reviews.select_related(
                        "user"
                    ).all(),
                    "trailer_url": get_youtube_embed_url(
                        movie.trailer_url
                    ),
                    "review_error":
                        "Rating must be between 1 and 5.",
                },
            )
        if Review.objects.filter(movie=movie, user=request.user).exists():
            messages.error(request, "You have already reviewed this movie.")
            return redirect("movie_detail", movie_id=movie.id) 
        Review.objects.create(
            movie=movie,
            user=request.user,
            rating=rating,
            comment=comment,
        )

        average_rating = Review.objects.filter(
            movie=movie
        ).aggregate(
            average=Avg("rating")
        )["average"]

        movie.rating = round(
            average_rating,
            1
        )

        movie.save(
            update_fields=["rating"]
        )

        return redirect(
            "movie_detail",
            movie_id=movie.id
        )

    return redirect(
        "movie_detail",
        movie_id=movie.id
    )


@login_required(login_url="/users/login/")
def edit_review(request, review_id):

    review = get_object_or_404(
        Review,
        id=review_id,
        user=request.user,
    )

    movie = review.movie

    if request.method == "POST":

        rating = request.POST.get("rating")
        comment = request.POST.get("comment")

        if not rating or not comment:

            return render(
                request,
                "movies/edit_review.html",
                {
                    "review": review,
                    "error":
                        "Rating and review are required.",
                },
            )

        try:
            rating = int(rating)

        except (TypeError, ValueError):
            rating = 0

        if rating < 1 or rating > 5:

            return render(
                request,
                "movies/edit_review.html",
                {
                    "review": review,
                    "error":
                        "Rating must be between 1 and 5.",
                },
            )

        review.rating = rating
        review.comment = comment

        review.save()

        average_rating = Review.objects.filter(
            movie=movie
        ).aggregate(
            average=Avg("rating")
        )["average"]

        movie.rating = round(
            average_rating,
            1
        )

        movie.save(
            update_fields=["rating"]
        )

        return redirect(
            "movie_detail",
            movie_id=movie.id
        )

    return render(
        request,
        "movies/edit_review.html",
        {
            "review": review
        },
    )


@login_required(login_url="/users/login/")
def report_review(request, review_id):

    review = get_object_or_404(
        Review,
        id=review_id
    )
    if review.user == request.user:
        messages.error(request, "You cannot report your own review.")
        return redirect("movie_detail", movie_id=review.movie.id)

    if request.method == "POST":

        reason = request.POST.get("reason")

        if reason:

            ReviewReport.objects.get_or_create(
                review=review,
                user=request.user,
                defaults={
                    "reason": reason
                },
            )

    return redirect(
        "movie_detail",
        movie_id=review.movie.id
    )


# =========================================================
# THEATER LIST
# =========================================================

def theater_list(request, movie_id):

    movie = get_object_or_404(
        Movie,
        id=movie_id
    )

    theaters = Theater.objects.filter(
        movie=movie
    )

    return render(
        request,
        "movies/theater_list.html",
        {
            "movie": movie,
            "theaters": theaters,
        },
    )


# =========================================================
# SEAT SELECTION
# =========================================================


def seat_selection(request, movie_id, theater_id):

    theater = get_object_or_404(
        Theater,
        id=theater_id,
        movie_id=movie_id
    )

    now = timezone.now()

    # Release expired or invalid reservations
    Booking.objects.filter(
        theater=theater,
        status="reserved"
    ).filter(
        Q(expires_at__isnull=True) |
        Q(expires_at__lte=now)
    ).update(
        status="cancelled"
    )

    seats = theater.seats.all().order_by("seat_number")

    active_bookings = Booking.objects.filter(
        theater=theater,
        status__in=["reserved", "booked"]
    )

    booking_status = {
        booking.seat_id: booking.status
        for booking in active_bookings
    }

    for seat in seats:
        seat.status = booking_status.get(
            seat.id,
            "available"
        )

    return render(
        request,
        "movies/seat_selection.html",
        {
            "theater": theater,
            "seats": seats,
        }
    )

# =========================================================
# RESERVE SEATS
# =========================================================


@login_required(login_url="/users/login/")
@transaction.atomic
def reserve_seats(request, movie_id, theater_id):

    # Only POST requests are allowed
    if request.method != "POST":
        return redirect(
            "seat_selection",
            movie_id=movie_id,
            theater_id=theater_id
        )

    theater = get_object_or_404(
        Theater,
        id=theater_id,
        movie_id=movie_id
    )

    # Get selected seats
    seat_ids = request.POST.getlist("seats")

    if not seat_ids:
        return redirect(
            "seat_selection",
            movie_id=movie_id,
            theater_id=theater_id
        )

    # Validate seat IDs
    try:
        seat_ids = [int(seat_id) for seat_id in seat_ids]
    except (TypeError, ValueError):
        return redirect(
            "seat_selection",
            movie_id=movie_id,
            theater_id=theater_id
        )

    # Reject duplicate seat IDs
    if len(seat_ids) != len(set(seat_ids)):
        return redirect(
            "seat_selection",
            movie_id=movie_id,
            theater_id=theater_id
        )

    now = timezone.now()

    # Release expired reservations
    Booking.objects.filter(
        theater=theater,
        status="reserved"
    ).filter(
        Q(expires_at__isnull=True) |
        Q(expires_at__lte=now)
    ).update(
        status="cancelled"
    )

    # Lock selected seats in consistent order
    seats = list(
        Seat.objects.select_for_update().filter(
            id__in=seat_ids,
            theater=theater
        ).order_by("id")
    )

    # Check whether every selected seat belongs to this theater
    if len(seats) != len(seat_ids):
        return redirect(
            "seat_selection",
            movie_id=movie_id,
            theater_id=theater_id
        )

    # Check for existing active reservations or confirmed bookings
    active_bookings = list(
        Booking.objects.select_for_update().filter(
            seat__in=seats,
            theater=theater,
            status__in=["reserved", "booked"]
        ).order_by("id")
    )

    if active_bookings:
        return redirect(
            "seat_selection",
            movie_id=movie_id,
            theater_id=theater_id
        )

    # Set reservation expiry to 2 minutes
    expires_at = now + timedelta(minutes=2)



    # Create one unique ID for this booking batch
    booking_group_id = uuid.uuid4()

    # Create reservation records
    for seat in seats:
        Booking.objects.create(
            user=request.user,
            seat=seat,
            movie=theater.movie,
            theater=theater,
            status="reserved",
            reserved_at=now,
            expires_at=expires_at,
            booking_group_id=booking_group_id
        )

    return redirect(
        "booking_summary",
        movie_id=movie_id,
        theater_id=theater_id
    )


# =========================================================
# BOOKING SUMMARY
# =========================================================

@login_required
def booking_summary(request, movie_id, theater_id):

    now = timezone.now()

    movie = get_object_or_404(Movie, id=movie_id)

    theater = get_object_or_404(
        Theater,
        id=theater_id,
        movie=movie
    )

    # STEP 1: Cancel expired reservations
    Booking.objects.filter(
        user=request.user,
        movie=movie,
        theater=theater,
        status="reserved",
        expires_at__isnull=False,
        expires_at__lte=now
    ).update(status="cancelled")

    # STEP 2: Get latest active reservation
    latest_booking = Booking.objects.filter(
        user=request.user,
        movie=movie,
        theater=theater,
        status="reserved",
        expires_at__isnull=False,
        expires_at__gt=now
    ).order_by("-reserved_at").first()

    # STEP 3: If no active reservation exists
    if not latest_booking:
        return redirect(
            "seat_selection",
            movie_id=movie.id,
            theater_id=theater.id
        )

    # STEP 4: Get seats from the same reservation
    bookings = Booking.objects.filter(
        user=request.user,
        movie=movie,
        theater=theater,
        reserved_at=latest_booking.reserved_at,
        status="reserved"
    ).select_related("seat")

    # STEP 5: Calculate total amount
    ticket_price = 250
    total_amount = bookings.count() * ticket_price

    # STEP 6: Send data to template
    context = {
    "movie": movie,
    "theater": theater,
    "bookings": bookings,
    "ticket_price": ticket_price,
    "total_amount": total_amount,
    "expires_at": latest_booking.expires_at,
    }

    return render(
        request,
        "movies/booking_summary.html",
        context
    )

# =========================================================
# PAYMENT - CREATE RAZORPAY ORDER
# =========================================================

@login_required
@ensure_csrf_cookie
def payment(request, booking_id):

    # STEP 1: Get the selected booking
    booking = get_object_or_404(
        Booking,
        id=booking_id,
        user=request.user
    )

    # STEP 2: Check booking status
    if booking.status != "reserved":
        return redirect(
            "booking_summary",
            movie_id=booking.movie.id,
            theater_id=booking.theater.id
        )

    now = timezone.now()

    # STEP 3: Get all seats from this reservation batch
    bookings = Booking.objects.filter(
        user=request.user,
        movie=booking.movie,
        theater=booking.theater,
        reserved_at=booking.reserved_at,
        status="reserved"
    ).select_related("seat")

    # STEP 4: Check whether seats are available
    if not bookings.exists():
        return redirect(
            "seat_selection",
            movie_id=booking.movie.id,
            theater_id=booking.theater.id
        )

    # STEP 5: Check reservation expiry
    if bookings.filter(
        expires_at__isnull=True
    ).exists() or bookings.filter(
        expires_at__lte=now
    ).exists():

        bookings.update(status="cancelled")

        return redirect(
            "seat_selection",
            movie_id=booking.movie.id,
            theater_id=booking.theater.id
        )

    # STEP 6: Calculate ticket price
    ticket_price = 250
    total_amount = bookings.count() * ticket_price

    # STEP 7: Get Razorpay client
    client = razorpay.Client(
        auth=(
            settings.RAZORPAY_KEY_ID,
            settings.RAZORPAY_KEY_SECRET
        )
    )

    
    # STEP 8: Overall upcoming-show seat occupancy

    active_reservation_cutoff = now - timedelta(minutes=2)

    upcoming_theaters = Theater.objects.filter(time__gte=now)

    occupancy_summary = upcoming_theaters.aggregate(
        total_seats=Count("seats", distinct=True),
        booked_seats=Count(
            "bookings__seat",
            filter=Q(
                bookings__status="booked",
                bookings__seat__theater_id=F("pk")
            ),
            distinct=True
        )
    )

    total_seats = occupancy_summary["total_seats"] or 0
    booked_seats = occupancy_summary["booked_seats"] or 0

    occupancy = (
        round((booked_seats / total_seats) * 100, 1)
        if total_seats else 0
    )

    # STEP 9: Reuse an existing pending payment if available

    payment_record = Payment.objects.filter(
        user=request.user,
        booking=booking,
        amount=total_amount,
        status="pending"
    ).order_by("-created_at").first()

    if payment_record:
        order_id = payment_record.razorpay_order_id

    else:
        # Create one Razorpay order for this booking batch
        order_data = {
            "amount": int(total_amount * 100),
            "currency": "INR",
            "payment_capture": 1
        }

        order = client.order.create(data=order_data)
        order_id = order["id"]

        # Save one payment record
        payment_record = Payment.objects.create(
            user=request.user,
            booking=booking,
            amount=total_amount,
            razorpay_order_id=order_id,
            status="pending"
        )

    # STEP 11: Send details to payment template
    context = {
        "booking": booking,
        "bookings": bookings,
        "ticket_price": ticket_price,
        "total_amount": total_amount,
        "razorpay_order_id": order_id,
        "razorpay_key_id": settings.RAZORPAY_KEY_ID,
        "razorpay_amount": int(total_amount * 100),
        "expires_at": booking.expires_at,
    }

    return render(
        request,
        "movies/payment.html",
        context
    )
# =========================================================
# VERIFY PAYMENT
# =========================================================

@login_required
@ensure_csrf_cookie
def verify_payment(request):

    # STEP 1: Accept only POST requests
    if request.method != "POST":
        return JsonResponse({
            "success": False,
            "message": "Invalid request method."
        }, status=405)

    # STEP 2: Get Razorpay response details
    razorpay_order_id = request.POST.get("razorpay_order_id")
    razorpay_payment_id = request.POST.get("razorpay_payment_id")
    razorpay_signature = request.POST.get("razorpay_signature")

    if not all([
        razorpay_order_id,
        razorpay_payment_id,
        razorpay_signature
    ]):
        return JsonResponse({
            "success": False,
            "message": "Payment details are missing."
        }, status=400)

    # STEP 3: Find the payment record
    payment_record = get_object_or_404(
        Payment,
        user=request.user,
        razorpay_order_id=razorpay_order_id
    )

    # STEP 4: Handle already successful payments
    if payment_record.status == "success":
        return JsonResponse({
            "success": True,
            "message": "Payment already verified."
        })

    if payment_record.status != "pending":
        return JsonResponse({
            "success": False,
            "message": "This payment is not pending."
        })

    # STEP 5: Initialize Razorpay
    client = razorpay.Client(
        auth=(
            settings.RAZORPAY_KEY_ID,
            settings.RAZORPAY_KEY_SECRET
        )
    )

    # STEP 6: Verify Razorpay signature
    try:
        client.utility.verify_payment_signature({
            "razorpay_order_id": razorpay_order_id,
            "razorpay_payment_id": razorpay_payment_id,
            "razorpay_signature": razorpay_signature
        })

    except razorpay.errors.SignatureVerificationError:
        return JsonResponse({
            "success": False,
            "message": "Payment signature verification failed."
        }, status=400)

    except Exception as e:
        return JsonResponse({
            "success": False,
            "message": "Unable to verify payment. Please try again."
        }, status=500)

    # STEP 7: Fetch payment details directly from Razorpay
    try:
        razorpay_payment = client.payment.fetch(
            razorpay_payment_id
        )

    except Exception:
        return JsonResponse({
            "success": False,
            "message": "Unable to fetch payment status from Razorpay."
        }, status=500)

    # STEP 8: Verify order ID and amount
    if razorpay_payment.get("order_id") != razorpay_order_id:
        return JsonResponse({
            "success": False,
            "message": "Payment order ID does not match."
        }, status=400)

    expected_amount = int(payment_record.amount * 100)

    if int(razorpay_payment.get("amount", 0)) != expected_amount:
        return JsonResponse({
            "success": False,
            "message": "Payment amount does not match."
        }, status=400)

    # STEP 9: Confirm payment is captured
    if razorpay_payment.get("status") != "captured":
        return JsonResponse({
            "success": False,
            "message": "Payment has not been captured yet."
        })
    # STEP 10: Recently released
    recently_released = (
    Movie.objects.filter(release_date__isnull=False)
    .order_by("-release_date")[:5]
    )

    # STEP 10A: Coming Soon movies
    coming_soon = (
    Movie.objects.filter(
        release_date__gt=timezone.localdate()
    )
    .order_by("release_date")[:8]
)

    # STEP 11: Start database transaction
    with transaction.atomic():

        payment_record = Payment.objects.select_for_update().get(
            id=payment_record.id
        )

        if payment_record.status == "success":
            return JsonResponse({
                "success": True,
                "message": "Payment already verified."
            })

        if payment_record.status != "pending":
            return JsonResponse({
                "success": False,
                "message": "Payment is no longer pending."
            })

        # STEP 12: Get the exact reservation batch
        bookings = Booking.objects.select_for_update().filter(
            user=request.user,
            movie=booking.movie,
            theater=booking.theater,
            reserved_at=booking.reserved_at
        )

        now = timezone.now()

        # STEP 13: Check whether reservation is still active
        active_bookings = bookings.filter(
            status="reserved",
            expires_at__isnull=False,
            expires_at__gt=now
        )

        
        if (
            not bookings.exists()
            or active_bookings.count() != bookings.count()
        ):
            # Payment captured, but reservation is no longer active.
            # Preserve payment evidence for manual reconciliation.
            payment_record.status = "success"
            payment_record.razorpay_payment_id = razorpay_payment_id
            payment_record.razorpay_signature = razorpay_signature
            payment_record.error_message = (
                "Payment captured, but reservation is no longer active. "
                "Manual booking reconciliation or refund is required."
            )
            payment_record.save()

            return JsonResponse({
                "success": False,
                "review_required": True,
                "message": (
                    "Payment was captured, but your seat reservation "
                    "needs manual verification. Please contact support."
                )
            }, status=409)

        # STEP 14: Confirm all seats in this reservation
        bookings.update(
            status="booked",
            booked_at=now
        )

        # STEP 15: Update payment record
        payment_record.status = "success"
        payment_record.razorpay_payment_id = razorpay_payment_id
        payment_record.razorpay_signature = razorpay_signature
        payment_record.error_message = None
        payment_record.save()

        # STEP 16: Create one ticket for every confirmed booking
        for confirmed_booking in bookings.filter(status="booked"):
            Ticket.objects.get_or_create(
                booking=confirmed_booking
            )
        # STEP 17: Send confirmation email after database commit
        transaction.on_commit(
            lambda: send_booking_confirmation_email(booking.id)
        )

# =========================================================
# CANCEL PAYMENT
# =========================================================

@login_required
@ensure_csrf_cookie
def cancel_payment(request):

    # STEP 1: Accept only POST requests
    if request.method != "POST":
        return JsonResponse({
            "success": False,
            "message": "Invalid request method."
        }, status=405)

    # STEP 2: Get Razorpay order ID
    razorpay_order_id = request.POST.get("razorpay_order_id")

    if not razorpay_order_id:
        return JsonResponse({
            "success": False,
            "message": "Razorpay order ID is required."
        }, status=400)

    # STEP 3: Find payment record
    payment_record = get_object_or_404(
        Payment,
        user=request.user,
        razorpay_order_id=razorpay_order_id
    )

    # STEP 4: Do not cancel an already successful payment
    if payment_record.status == "success":
        return JsonResponse({
            "success": True,
            "message": "Payment is already successful."
        })

    # STEP 5: Keep payment pending
    # Closing the checkout window does not prove payment failure.
    if payment_record.status == "pending":
        return JsonResponse({
            "success": True,
            "message": (
                "Checkout closed. Your reservation is retained "
                "while payment status is checked."
            )
        })

    # STEP 6: Handle other payment statuses
    return JsonResponse({
        "success": False,
        "message": "This payment is no longer pending."
    })


# =========================================================
# MARK PAYMENT FAILED + RELEASE SEATS
# =========================================================

@login_required
def _mark_payment_failed(order_id, reason):

    # STEP 1: Start database transaction
    with transaction.atomic():

        # STEP 2: Find and lock payment record
        payment_record = Payment.objects.select_for_update().filter(
            razorpay_order_id=order_id
        ).first()

        if not payment_record:
            return False

        # STEP 3: Do not modify successful payments
        if payment_record.status == "success":
            return False

        # STEP 4: Only process pending payments
        if payment_record.status != "pending":
            return False

        # STEP 5: Get original booking
        booking = payment_record.booking

        # STEP 6: Get exact reservation batch
        bookings = Booking.objects.select_for_update().filter(
            user=payment_record.user,
            movie=booking.movie,
            theater=booking.theater,
            reserved_at=booking.reserved_at,
            status="reserved"
        )

        # STEP 7: Mark payment as failed
        payment_record.status = "failed"
        payment_record.error_message = str(reason)
        payment_record.save(
            update_fields=[
                "status",
                "error_message",
                "updated_at"
            ]
        )

        # STEP 8: Release reserved seats
        bookings.update(status="cancelled")

    return True


# =========================================================
# BOOKING CONFIRMATION
# =========================================================

@login_required
def booking_confirmation(request, booking_id):

    # STEP 1: Get the user's booking
    booking = get_object_or_404(
        Booking,
        id=booking_id,
        user=request.user,
        status="booked"
    )

    # STEP 2: Get all bookings from the same reservation batch
    bookings = Booking.objects.filter(
        user=request.user,
        movie=booking.movie,
        theater=booking.theater,
        reserved_at=booking.reserved_at,
        status="booked"
    ).select_related("seat", "movie", "theater")

    # STEP 3: Find the successful payment
    payment_record = Payment.objects.filter(
        user=request.user,
        booking__in=bookings,
        status="success"
    ).order_by("-created_at").first()

    # STEP 4: If payment is not successful
    if not payment_record:
        return redirect(
            "booking_summary",
            movie_id=booking.movie.id,
            theater_id=booking.theater.id
        )

    # STEP 5: Calculate booking details
    ticket_price = 250
    total_amount = bookings.count() * ticket_price

    # STEP 6: Prepare template context
    context = {
        "booking": booking,
        "bookings": bookings,
        "movie": booking.movie,
        "theater": booking.theater,
        "payment": payment_record,
        "ticket_price": ticket_price,
        "total_amount": total_amount,
    }

    # STEP 7: Display confirmation page
    return render(
        request,
        "movies/booking_confirmation.html",
        context
    )


# =========================================================
# CUSTOMER BOOKING CANCELLATION WITH AUTOMATIC REFUND
# =========================================================


@login_required(login_url="/users/login/")
def cancel_booking(request, booking_id):

    # STEP 1: Accept only POST requests
    if request.method != "POST":
        return JsonResponse({
            "success": False,
            "message": "Invalid request method."
        }, status=405)

    # STEP 2: Find the customer's booking
    booking = get_object_or_404(
        Booking,
        id=booking_id,
        user=request.user
    )

    # STEP 3: Check booking status
    if booking.status != "booked":
        return JsonResponse({
            "success": False,
            "message": "Only confirmed bookings can be cancelled."
        }, status=400)

    now = timezone.now()

    # STEP 4: Check cancellation cutoff
    cutoff_hours = getattr(
        settings,
        "BOOKING_CANCELLATION_CUTOFF_HOURS",
        2
    )

    cancellation_deadline = (
        booking.theater.time - timedelta(hours=cutoff_hours)
    )

    if now > cancellation_deadline:
        return JsonResponse({
            "success": False,
            "message": (
                f"Automatic cancellation is allowed only "
                f"at least {cutoff_hours} hours before showtime."
            )
        }, status=400)

    # STEP 5: Identify the complete booking batch
    if booking.booking_group_id:
        batch = Booking.objects.filter(
            user=request.user,
            movie=booking.movie,
            theater=booking.theater,
            booking_group_id=booking.booking_group_id
        )
    else:
        # Fallback for bookings created before booking_group_id
        batch = Booking.objects.filter(
            user=request.user,
            movie=booking.movie,
            theater=booking.theater,
            reserved_at=booking.reserved_at,
            booking_group_id__isnull=True
        )

    # STEP 6: Lock and verify the complete booking batch
    with transaction.atomic():

        locked_bookings = list(
            Booking.objects.select_for_update().filter(
                id__in=batch.values("id")
            )
        )

        if not locked_bookings:
            return JsonResponse({
                "success": False,
                "message": "Booking batch not found."
            }, status=404)

        if any(
            item.status != "booked"
            for item in locked_bookings
        ):
            return JsonResponse({
                "success": False,
                "message": "This booking batch cannot be cancelled."
            }, status=400)

        batch_ids = [item.id for item in locked_bookings]

        # STEP 7: Find the successful payment
        payments = Payment.objects.filter(
            user=request.user,
            booking_id__in=batch_ids,
            status="success"
        ).order_by("-created_at")

        if payments.count() != 1:
            return JsonResponse({
                "success": False,
                "message": (
                    "A unique successful payment could not be found. "
                    "Please contact support."
                )
            }, status=400)

        payment_record = payments.first()

    # STEP 8: Request a full automatic refund
    try:
        refund = issue_refund(
            payment_id=payment_record.id,
            source="automatic",
            reason=(
                "Customer cancellation within the "
                "permitted cancellation period."
            ),
            reuse_existing=True
        )

    except ValueError as exc:
        return JsonResponse({
            "success": False,
            "message": str(exc)
        }, status=400)

    except razorpay.errors.BadRequestError:
        return JsonResponse({
            "success": False,
            "message": (
                "Razorpay rejected the refund request. "
                "Please contact support."
            )
        }, status=400)

    except (
        razorpay.errors.GatewayError,
        razorpay.errors.ServerError
    ):
        return JsonResponse({
            "success": False,
            "message": (
                "Razorpay could not confirm the refund. "
                "Your booking remains confirmed."
            )
        }, status=503)

    except Exception:
        return JsonResponse({
            "success": False,
            "message": (
                "Unable to process the refund. "
                "Your booking remains confirmed."
            )
        }, status=500)

    # STEP 9: Release seats ONLY after refund is processed
    if refund.status == "pending":
        return JsonResponse({
            "success": False,
            "message": (
                "Your refund is still being processed. "
                "Your booking remains confirmed until the refund completes."
            ),
            "refund_status": "pending",
            "refund_amount": str(refund.amount)
        }, status=202)

    if refund.status == "failed":
        return JsonResponse({
            "success": False,
            "message": (
                "Refund was unsuccessful. "
                "Your booking remains confirmed."
            ),
            "refund_status": "failed"
        }, status=400)

    if refund.status != "processed":
        return JsonResponse({
            "success": False,
            "message": (
                "Refund status requires reconciliation. "
                "Your booking remains confirmed."
            )
        }, status=503)

    # STEP 10: Mark the complete batch as cancelled
    with transaction.atomic():

        final_bookings = list(
            Booking.objects.select_for_update().filter(
                id__in=batch_ids
            )
        )

        if len(final_bookings) != len(batch_ids):
            return JsonResponse({
                "success": False,
                "message": "Booking batch changed. Please contact support."
            }, status=409)

        if any(
            item.status != "booked"
            for item in final_bookings
        ):
            return JsonResponse({
                "success": False,
                "message": (
                    "Booking status changed. "
                    "Please contact support for reconciliation."
                )
            }, status=409)

        Booking.objects.filter(
            id__in=batch_ids,
            status="booked"
        ).update(status="cancelled")

        transaction.on_commit(
            lambda ids=list(batch_ids): send_booking_cancellation_email(ids)
        )
    # STEP 11: Return the result
    return JsonResponse({
        "success": True,
        "message": (
            "Booking cancelled successfully. "
            "Your refund has been processed."
        ),
        "refund_status": refund.status,
        "refund_amount": str(refund.amount)
    })



# ======Admin dashboard======

@user_passes_test(
    lambda user: user.is_authenticated and user.is_active and user.is_staff,
    login_url="/users/login/"
)
def admin_dashboard(request):

    now = timezone.now()

    # STEP 1: Read date filters
    start_date = request.GET.get("start_date", "").strip()
    end_date = request.GET.get("end_date", "").strip()

    start_datetime = None
    end_datetime = None
    date_error = ""

    # STEP 2: Validate dates
    try:
        parsed_start = None
        parsed_end = None

        if start_date:
            parsed_start = datetime.strptime(
                start_date, "%Y-%m-%d"
            ).date()

        if end_date:
            parsed_end = datetime.strptime(
                end_date, "%Y-%m-%d"
            ).date()

        if parsed_start and parsed_end and parsed_start > parsed_end:
            raise ValueError

        if parsed_start:
            start_datetime = timezone.make_aware(
                datetime.combine(parsed_start, time.min)
            )

        if parsed_end:
            end_datetime = timezone.make_aware(
                datetime.combine(parsed_end, time.max)
            )

    except ValueError:
        date_error = (
            "Invalid date range. Please select valid dates "
            "with the start date before the end date."
        )
        start_date = ""
        end_date = ""
        start_datetime = None
        end_datetime = None

    # STEP 3: Booking filters
    booking_filters = Q()

    if start_datetime:
        booking_filters &= Q(booked_at__gte=start_datetime)

    if end_datetime:
        booking_filters &= Q(booked_at__lte=end_datetime)

    # STEP 4: Payment filters
    payment_filters = Q()

    if start_datetime:
        payment_filters &= Q(created_at__gte=start_datetime)

    if end_datetime:
        payment_filters &= Q(created_at__lte=end_datetime)

    # STEP 5: Cancellation filters
    cancellation_filters = Q()

    if start_datetime:
        cancellation_filters &= Q(reserved_at__gte=start_datetime)

    if end_datetime:
        cancellation_filters &= Q(reserved_at__lte=end_datetime)

    # STEP 6: Refund filters
    refund_filters = Q()

    if start_datetime:
        refund_filters &= Q(created_at__gte=start_datetime)

    if end_datetime:
        refund_filters &= Q(created_at__lte=end_datetime)

    # STEP 7: Summary cards
    total_bookings = Booking.objects.filter(
        booking_filters,
        status="booked"
    ).count()

    total_revenue = Payment.objects.filter(
        payment_filters,
        status="success"
    ).aggregate(
        total=Sum("amount")
    )["total"] or 0

    cancelled_bookings = Booking.objects.filter(
        cancellation_filters,
        status="cancelled"
    ).count()

        
    # STEP 8: Overall upcoming-show seat occupancy
    occupancy_summary = Theater.objects.filter(
        time__gte=now
    ).aggregate(
        total_seats=Count("seats", distinct=True),

        booked_seats=Count(
            "bookings__seat",
            filter=Q(
                bookings__status="booked",
                bookings__seat__theater_id=F("pk")
            ),
            distinct=True
        ),

        reserved_seats=Count(
            "bookings__seat",
            filter=Q(
                bookings__status="reserved",
                bookings__expires_at__gt=now,
                bookings__seat__theater_id=F("pk")
            ),
            distinct=True
        )
    )

    total_seats = occupancy_summary["total_seats"] or 0
    booked_seats = occupancy_summary["booked_seats"] or 0
    reserved_seats = occupancy_summary["reserved_seats"] or 0

    occupancy = (
        round(
            ((booked_seats + reserved_seats) / total_seats) * 100,
            1
        )
        if total_seats else 0
    )


    # STEP 8A: Seat occupancy for each upcoming screening
    theater_occupancy = (
        Theater.objects.filter(time__gte=now)
        .select_related("movie")
        .annotate(
            total_seats=Count("seats", distinct=True),

            booked_seats=Count(
                "bookings__seat",
                filter=Q(
                    bookings__status="booked",
                    bookings__seat__theater_id=F("pk")
                ),
                distinct=True
            ),

            reserved_seats=Count(
                "bookings__seat",
                filter=Q(
                    bookings__status="reserved",
                    bookings__expires_at__gt=now,
                    bookings__seat__theater_id=F("pk")
                ),
                distinct=True
            )
        )
        .order_by("time")
    )

    for show in theater_occupancy:
        show.available_seats = max(
            show.total_seats - show.booked_seats - show.reserved_seats,
            0
        )

        show.occupancy_percentage = (
            round(
                (
                    (show.booked_seats + show.reserved_seats)
                    / show.total_seats
                ) * 100,
                1
            )
            if show.total_seats else 0
        )

    # STEP 9: Monthly booking trends
    monthly_bookings = (
        Booking.objects.filter(
            booking_filters,
            status="booked",
            booked_at__isnull=False
        )
        .annotate(month=TruncMonth("booked_at"))
        .values("month")
        .annotate(total=Count("id"))
        .order_by("month")
    )

    # STEP 10: Monthly revenue trends
    monthly_revenue = (
        Payment.objects.filter(
            payment_filters,
            status="success"
        )
        .annotate(month=TruncMonth("created_at"))
        .values("month")
        .annotate(total=Sum("amount"))
        .order_by("month")
    )

    # STEP 10A: Daily revenue trends
    daily_revenue = (
        Payment.objects.filter(
            payment_filters,
            status="success"
        )
        .annotate(day=TruncDay("created_at"))
        .values("day")
        .annotate(total=Sum("amount"))
        .order_by("day")
    )

    # STEP 10B: Weekly revenue trends
    weekly_revenue = (
        Payment.objects.filter(
            payment_filters,
            status="success"
        )
        .annotate(week=TruncWeek("created_at"))
        .values("week")
        .annotate(total=Sum("amount"))
        .order_by("week")
    )

    # STEP 10C: Yearly revenue trends
    yearly_revenue = (
        Payment.objects.filter(
            payment_filters,
            status="success"
        )
        .annotate(year=TruncYear("created_at"))
        .values("year")
        .annotate(total=Sum("amount"))
        .order_by("year")
    )

    # STEP 10D: Monthly user growth
    user_growth = User.objects.all()

    if start_datetime:
        user_growth = user_growth.filter(
            date_joined__gte=start_datetime
        )

    if end_datetime:
        user_growth = user_growth.filter(
            date_joined__lte=end_datetime
        )

    user_growth = (
        user_growth
        .annotate(month=TruncMonth("date_joined"))
        .values("month")
        .annotate(total=Count("id"))
        .order_by("month")
    )

    # STEP 11: Popular movies
    popular_movies = (
        Booking.objects.filter(
            booking_filters,
            status="booked"
        )
        .values("movie__name")
        .annotate(total=Count("id"))
        .order_by("-total")[:5]
    )

    # STEP 12: Popular theaters
    popular_theaters = (
        Booking.objects.filter(
            booking_filters,
            status="booked"
        )
        .values("theater__name")
        .annotate(total=Count("id"))
        .order_by("-total")[:5]
    )

    # STEP 13: Peak booking hours
    peak_hours = (
        Booking.objects.filter(
            booking_filters,
            status="booked",
            reserved_at__isnull=False
        )
        .annotate(hour=ExtractHour("reserved_at"))
        .values("hour")
        .annotate(total=Count("id"))
        .order_by("hour")
    )

    # STEP 14: Recent cancellations
    recent_cancellations = (
    Booking.objects.filter(
        Q(status="cancelled") & cancellation_filters
    )
    .select_related("user", "movie", "theater", "seat")
    .order_by("-reserved_at")[:10]
    )

        # STEP 15: Optimized refund reporting
    refunds = Refund.objects.filter(refund_filters)

    refund_summary = refunds.aggregate(
        total_refunded_amount=Sum(
            "amount",
            filter=Q(status="processed")
        ),
        total_processed_refunds=Count(
            "id",
            filter=Q(status="processed")
        ),
        total_pending_refunds=Count(
            "id",
            filter=Q(status="pending")
        ),
        total_failed_refunds=Count(
            "id",
            filter=Q(status="failed")
        )
    )

    total_refunded_amount = (
        refund_summary["total_refunded_amount"] or 0
    )

    total_processed_refunds = (
        refund_summary["total_processed_refunds"]
    )

    total_pending_refunds = (
        refund_summary["total_pending_refunds"]
    )

    total_failed_refunds = (
        refund_summary["total_failed_refunds"]
    )

    # STEP 16: Dashboard context
    context = {
        "total_bookings": total_bookings,
        "total_revenue": round(total_revenue, 2),
        "cancelled_bookings": cancelled_bookings,
        "occupancy": occupancy,
        "theater_occupancy": theater_occupancy,

        "monthly_bookings": list(monthly_bookings),
        "monthly_revenue": list(monthly_revenue),

        "daily_revenue": list(daily_revenue),
        "weekly_revenue": list(weekly_revenue),
        "yearly_revenue": list(yearly_revenue),

        "user_growth": list(user_growth),

        "popular_movies": list(popular_movies),
        "popular_theaters": list(popular_theaters),

        "peak_hours": list(peak_hours),
        "recent_cancellations": recent_cancellations,

        "total_refunded_amount": round(total_refunded_amount, 2),
        "total_processed_refunds": total_processed_refunds,
        "total_pending_refunds": total_pending_refunds,
        "total_failed_refunds": total_failed_refunds,

        "start_date": start_date,
        "end_date": end_date,
        "date_error": date_error,
    }

    return render(
        request,
        "movies/admin_dashboard.html",
        context
    )


@user_passes_test(
    lambda user: user.is_authenticated and user.is_active and user.is_staff,
    login_url="/users/login/"
)
def export_bookings_csv(request):

    # STEP 1: Read and validate date filters
    start_date = request.GET.get("start_date", "").strip()
    end_date = request.GET.get("end_date", "").strip()

    bookings = Booking.objects.select_related(
        "user",
        "movie",
        "theater",
        "seat"
    ).order_by("-reserved_at")

    try:
        parsed_start = (
            datetime.strptime(start_date, "%Y-%m-%d").date()
            if start_date else None
        )

        parsed_end = (
            datetime.strptime(end_date, "%Y-%m-%d").date()
            if end_date else None
        )

        # Validate date range
        if parsed_start and parsed_end and parsed_start > parsed_end:
            return HttpResponse(
                "Start date cannot be after end date.",
                status=400
            )

        current_tz = timezone.get_current_timezone()

        # Filter start date
        if parsed_start:
            start_datetime = timezone.make_aware(
                datetime.combine(parsed_start, time.min),
                current_tz
            )
            bookings = bookings.filter(
                booked_at__gte=start_datetime
            )

        # Filter end date (inclusive)
        if parsed_end:
            end_datetime = timezone.make_aware(
                datetime.combine(
                    parsed_end + timedelta(days=1),
                    time.min
                ),
                current_tz
            )
            bookings = bookings.filter(
                booked_at__lt=end_datetime
            )

    except ValueError:
        return HttpResponse(
            "Invalid date format. Use YYYY-MM-DD.",
            status=400
        )

    # STEP 2: Create CSV response
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = (
        'attachment; filename="bookmyseat_bookings.csv"'
    )

    writer = csv.writer(response)

    # STEP 3: Write CSV headings
    writer.writerow([
        "Booking ID",
        "Username",
        "Movie",
        "Theater",
        "Seat",
        "Status",
        "Reserved At",
        "Booked At",
    ])

    # STEP 4: Write booking records
    for booking in bookings.iterator(chunk_size=2000):
        writer.writerow([
            booking.id,
            booking.user.username if booking.user else "",
            booking.movie,
            booking.theater,
            booking.seat,
            booking.status,
            booking.reserved_at,
            booking.booked_at,
        ])

    # STEP 5: Return CSV response
    return response



@login_required
@user_passes_test(lambda user: user.is_active and user.is_staff)
def export_refunds_csv(request):

    start_date = request.GET.get("start_date", "").strip()
    end_date = request.GET.get("end_date", "").strip()

    refunds = Refund.objects.select_related(
        "payment",
        "payment__booking",
        "payment__user",
        "initiated_by"
    ).order_by("-created_at")

    try:
        parsed_start = (
            datetime.strptime(start_date, "%Y-%m-%d").date()
            if start_date else None
        )

        parsed_end = (
            datetime.strptime(end_date, "%Y-%m-%d").date()
            if end_date else None
        )

        if parsed_start and parsed_end and parsed_start > parsed_end:
            return HttpResponse(
                "Start date cannot be after end date.",
                status=400
            )

        current_tz = timezone.get_current_timezone()

        if parsed_start:
            start_datetime = timezone.make_aware(
                datetime.combine(parsed_start, time.min),
                current_tz
            )
            refunds = refunds.filter(created_at__gte=start_datetime)

        if parsed_end:
            end_datetime = timezone.make_aware(
                datetime.combine(
                    parsed_end + timedelta(days=1),
                    time.min
                ),
                current_tz
            )
            refunds = refunds.filter(created_at__lt=end_datetime)

    except ValueError:
        return HttpResponse(
            "Invalid date format. Use YYYY-MM-DD.",
            status=400
        )

    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = (
        'attachment; filename="bookmyseat_refunds.csv"'
    )

    writer = csv.writer(response)

    writer.writerow([
        "Refund ID",
        "Booking ID",
        "Username",
        "Payment ID",
        "Razorpay Refund ID",
        "Amount",
        "Status",
        "Source",
        "Reason",
        "Initiated By",
        "Created At",
        "Processed At",
        "Error Message",
    ])

    for refund in refunds.iterator(chunk_size=2000):
        payment = refund.payment
        booking = payment.booking

        writer.writerow([
            refund.id,
            booking.id,
            payment.user.username if payment.user else "",
            payment.id,
            refund.razorpay_refund_id or "",
            refund.amount,
            refund.status,
            refund.source,
            refund.reason,
            refund.initiated_by.username if refund.initiated_by else "",
            refund.created_at,
            refund.processed_at or "",
            refund.error_message or "",
        ])

    return response

@login_required
def download_ticket(request, booking_id):
    try:
        return generate_ticket_pdf(
            booking_id=booking_id,
            user=request.user
        )
    except ValueError as error:
        messages.error(request, str(error))
        return redirect("profile")


def verify_ticket(request, ticket_code):
    ticket = Ticket.objects.select_related(
        "booking",
        "booking__movie",
        "booking__theater",
        "booking__seat"
    ).filter(
        ticket_code=ticket_code,
        booking__status="booked"
    ).first()

    if not ticket:
        return render(
            request,
            "movies/ticket_verification.html",
            {"valid": False}
        )

    return render(
        request,
        "movies/ticket_verification.html",
        {
            "valid": True,
            "ticket": ticket
        }
    )


from django.db import models
from django.contrib.auth.models import User
from django.core.validators import MinValueValidator, MaxValueValidator
import uuid
from django.utils import timezone

class Genre(models.Model):
    name = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.name


class Language(models.Model):
    name = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.name


class CastMember(models.Model):
    name = models.CharField(max_length=150)
    role = models.CharField(max_length=150, blank=True)

    def __str__(self):
        return self.name


class Movie(models.Model):
    name = models.CharField(max_length=225)
    image = models.ImageField(upload_to="movies/")

    genres = models.ManyToManyField(Genre, related_name="movies")
    languages = models.ManyToManyField(Language, related_name="movies")
    cast_members = models.ManyToManyField(
        CastMember,
        related_name="movies"
    )

    rating = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        default=0
    )

    # Keeping the old cast field temporarily
    cast = models.TextField(blank=True, null=True)
    description = models.TextField(blank=True, null=True)
    age_certification = models.CharField(max_length=10, blank=True)

    duration = models.PositiveIntegerField(
        help_text="Duration in minutes"
    )

    release_date = models.DateField(null=True, blank=True)

    trailer_url = models.URLField(
        blank=True,
        help_text="YouTube trailer URL"
    )

    def __str__(self):
        return self.name


class MoviePoster(models.Model):
    movie = models.ForeignKey(
        Movie,
        on_delete=models.CASCADE,
        related_name="posters"
    )
    image = models.ImageField(upload_to="movies/posters/")

    def __str__(self):
        return f"{self.movie.name} Poster"


class Theater(models.Model):
    name = models.CharField(max_length=255)

    city = models.CharField(
        max_length=100,
        blank=True,
        db_index=True
    )

    movie = models.ForeignKey(
        Movie,
        on_delete=models.CASCADE,
        related_name="theaters"
    )

    time = models.DateTimeField()

    class Meta:
        indexes = [
            models.Index(
                fields=["time"],
                name="theater_time_idx"
            ),
        ]

    def __str__(self):
        return f"{self.name} - {self.movie.name} at {self.time}"


class Seat(models.Model):
    theater = models.ForeignKey(
        Theater,
        on_delete=models.CASCADE,
        related_name="seats"
    )

    seat_number = models.CharField(max_length=10)

    def __str__(self):
        return f"{self.seat_number} in {self.theater.name}"


class Booking(models.Model):

    STATUS_CHOICES = [
        ("reserved", "Reserved"),
        ("booked", "Booked"),
        ("cancelled", "Cancelled"),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="bookings"
    )

    seat = models.ForeignKey(
        Seat,
        on_delete=models.CASCADE,
        related_name="bookings"
    )

    movie = models.ForeignKey(
        Movie,
        on_delete=models.CASCADE,
        related_name="bookings"
    )

    theater = models.ForeignKey(
        Theater,
        on_delete=models.CASCADE,
        related_name="bookings"
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="reserved"
    )

    reserved_at = models.DateTimeField(default=timezone.now)

    booking_group_id = models.UUIDField(
        null=True,
        blank=True,
        db_index=True,
        editable=False
    )

    expires_at = models.DateTimeField(null=True, blank=True)
    booked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["status", "booked_at"],
                name="booking_status_booked_idx"
            ),
            models.Index(
                fields=["status", "reserved_at"],
                name="booking_status_reserved_idx"
            ),
        ]

    def __str__(self):
        return (
            f"{self.user.username} - "
            f"{self.seat.seat_number} - "
            f"{self.status}"
        )


# Task 6: Automated Ticket Generation and Email Confirmation
class Ticket(models.Model):

    EMAIL_STATUS_CHOICES = [
        ("pending", "Pending"),
        ("sent", "Sent"),
        ("failed", "Failed"),
    ]

    booking = models.OneToOneField(
        Booking,
        on_delete=models.CASCADE,
        related_name="ticket"
    )

    ticket_code = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False
    )

    email_status = models.CharField(
        max_length=20,
        choices=EMAIL_STATUS_CHOICES,
        default="pending"
    )

    email_attempts = models.PositiveIntegerField(default=0)

    email_sent_at = models.DateTimeField(
        null=True,
        blank=True
    )

    email_error = models.TextField(
        blank=True,
        null=True
    )

    issued_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return (
            f"Ticket {self.ticket_code} - "
            f"Booking {self.booking_id}"
        )


class Review(models.Model):

    movie = models.ForeignKey(
        Movie,
        on_delete=models.CASCADE,
        related_name="reviews"
    )

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="reviews"
    )

    rating = models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )

    comment = models.TextField()

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["movie", "user"],
                name="unique_review_per_user_per_movie"
            ),
            models.CheckConstraint(
                condition=models.Q(rating__gte=1, rating__lte=5),
                name="review_rating_between_1_and_5"
            )
        ]

    def __str__(self):
        return (
            f"{self.user.username} - "
            f"{self.movie.name} - {self.rating}"
        )


class ReviewReport(models.Model):

    review = models.ForeignKey(
        Review,
        on_delete=models.CASCADE,
        related_name="reports"
    )

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="review_reports"
    )

    reason = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Report by {self.user.username}"

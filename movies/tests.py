
from datetime import timedelta

from django.test import TestCase
from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone
import uuid
from .models import Movie, Theater, Seat, Booking, Review

from .views import get_youtube_embed_url

class ReviewFunctionalityTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="testuser",
            password="testpassword123"
        )

        self.other_user = User.objects.create_user(
            username="otheruser",
            password="testpassword123"
        )

        self.movie = Movie.objects.create(
            name="Test Movie",
            image="movies/test.jpg",
            duration=120,
            rating=0
        )

        self.theater = Theater.objects.create(
            name="Test Theater",
            movie=self.movie,
            time=timezone.now() - timedelta(hours=2)
        )

        self.seat = Seat.objects.create(
            theater=self.theater,
            seat_number="A1"
        )

        Booking.objects.create(
    user=self.user,
    seat=self.seat,
    movie=self.movie,
    theater=self.theater,
    status="booked",
    booking_group_id=uuid.uuid4()
)

        self.client.force_login(self.user)

    def test_user_can_add_review(self):
        response = self.client.post(
            reverse("add_review", args=[self.movie.id]),
            {
                "rating": 4,
                "comment": "Good movie"
            }
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            Review.objects.filter(
                movie=self.movie,
                user=self.user
            ).exists()
        )

        self.movie.refresh_from_db()
        self.assertEqual(float(self.movie.rating), 4.0)

    def test_duplicate_review_is_prevented(self):
        Review.objects.create(
            movie=self.movie,
            user=self.user,
            rating=4,
            comment="First review"
        )

        response = self.client.post(
            reverse("add_review", args=[self.movie.id]),
            {
                "rating": 5,
                "comment": "Second review"
            }
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Review.objects.filter(
                movie=self.movie,
                user=self.user
            ).count(),
            1
        )

    def test_invalid_rating_is_rejected(self):
        response = self.client.post(
            reverse("add_review", args=[self.movie.id]),
            {
                "rating": 6,
                "comment": "Invalid rating"
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            Review.objects.filter(
                movie=self.movie,
                user=self.user
            ).exists()
        )

    def test_review_owner_can_edit_review(self):
        review = Review.objects.create(
            movie=self.movie,
            user=self.user,
            rating=3,
            comment="Average movie"
        )

        response = self.client.post(
            reverse("edit_review", args=[review.id]),
            {
                "rating": 5,
                "comment": "Excellent movie"
            }
        )

        self.assertEqual(response.status_code, 302)

        review.refresh_from_db()
        self.assertEqual(review.rating, 5)
        self.assertEqual(review.comment, "Excellent movie")

        self.movie.refresh_from_db()
        self.assertEqual(float(self.movie.rating), 5.0)

    def test_other_user_cannot_edit_review(self):
        review = Review.objects.create(
            movie=self.movie,
            user=self.user,
            rating=4,
            comment="Good movie"
        )

        self.client.force_login(self.other_user)

        response = self.client.get(
            reverse("edit_review", args=[review.id])
        )

        self.assertEqual(response.status_code, 404)

class YouTubeTrailerTests(TestCase):

    def test_valid_watch_url(self):
        url = "https://www.youtube.com/watch?v=abcdefghijk"
        self.assertEqual(
            get_youtube_embed_url(url),
            "https://www.youtube.com/embed/abcdefghijk"
        )

    def test_valid_short_url(self):
        url = "https://youtu.be/abcdefghijk"
        self.assertEqual(
            get_youtube_embed_url(url),
            "https://www.youtube.com/embed/abcdefghijk"
        )

    def test_valid_embed_url(self):
        url = "https://www.youtube.com/embed/abcdefghijk"
        self.assertEqual(
            get_youtube_embed_url(url),
            "https://www.youtube.com/embed/abcdefghijk"
        )

    def test_valid_shorts_url(self):
        url = "https://www.youtube.com/shorts/abcdefghijk"
        self.assertEqual(
            get_youtube_embed_url(url),
            "https://www.youtube.com/embed/abcdefghijk"
        )

    def test_http_url_is_rejected(self):
        url = "http://www.youtube.com/watch?v=abcdefghijk"
        self.assertIsNone(get_youtube_embed_url(url))

    def test_non_youtube_url_is_rejected(self):
        url = "https://example.com/video"
        self.assertIsNone(get_youtube_embed_url(url))

    def test_invalid_video_id_is_rejected(self):
        url = "https://www.youtube.com/watch?v=invalid"
        self.assertIsNone(get_youtube_embed_url(url))
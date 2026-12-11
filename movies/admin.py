
from django.contrib import admin
from .models import (
    Movie,
    MoviePoster,
    Genre,
    Language,
    CastMember,
    Theater,
    Seat,
    Booking,
    Review,
    ReviewReport,
)


class MoviePosterInline(admin.TabularInline):
    model = MoviePoster
    extra = 1


@admin.register(Movie)
class MovieAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "rating",
        "age_certification",
        "duration",
        "release_date",
    )
    list_filter = (
        "genres",
        "languages",
        "age_certification",
    )
    search_fields = ("name", "description", "cast")
    filter_horizontal = ("genres", "languages", "cast_members")
    inlines = [MoviePosterInline]
    ordering = ("name",)


@admin.register(Genre)
class GenreAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)
    ordering = ("name",)


@admin.register(Language)
class LanguageAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)
    ordering = ("name",)


@admin.register(CastMember)
class CastMemberAdmin(admin.ModelAdmin):
    list_display = ("name", "role")
    search_fields = ("name", "role")
    ordering = ("name",)


@admin.register(Theater)
class TheaterAdmin(admin.ModelAdmin):
    list_display = ("name", "movie", "time")
    list_filter = ("movie", "time")
    search_fields = ("name", "movie__name")
    date_hierarchy = "time"
    ordering = ("time",)


@admin.register(Seat)
class SeatAdmin(admin.ModelAdmin):
    list_display = ("seat_number", "theater")
    list_filter = ("theater",)
    search_fields = ("seat_number", "theater__name")


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "movie",
        "theater",
        "seat",
        "status",
        "reserved_at",
        "expires_at",
        "booked_at",
    )
    list_filter = ("status", "movie", "theater")
    search_fields = (
        "user__username",
        "movie__name",
        "theater__name",
        "seat__seat_number",
    )
    readonly_fields = ("reserved_at",)
    ordering = ("-reserved_at",)


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = (
        "movie",
        "user",
        "rating",
        "created_at",
        "updated_at",
    )
    list_filter = ("rating", "created_at")
    search_fields = (
        "movie__name",
        "user__username",
        "comment",
    )
    readonly_fields = ("created_at", "updated_at")
    ordering = ("-created_at",)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        self.update_movie_rating(obj.movie_id)

    def delete_model(self, request, obj):
        movie_id = obj.movie_id
        super().delete_model(request, obj)
        self.update_movie_rating(movie_id)

    def delete_queryset(self, request, queryset):
        movie_ids = list(
            queryset.values_list("movie_id", flat=True).distinct()
        )
        super().delete_queryset(request, queryset)

        for movie_id in movie_ids:
            self.update_movie_rating(movie_id)

    def update_movie_rating(self, movie_id):
        from django.db.models import Avg
        from .models import Movie

        average_rating = Review.objects.filter(
            movie_id=movie_id
        ).aggregate(average=Avg("rating"))["average"]

        Movie.objects.filter(id=movie_id).update(
            rating=round(average_rating, 1)
            if average_rating is not None else 0
        )

@admin.register(ReviewReport)
class ReviewReportAdmin(admin.ModelAdmin):
    list_display = ("review", "user", "reason", "created_at")
    list_filter = ("created_at",)
    search_fields = (
        "review__movie__name",
        "review__user__username",
        "user__username",
        "reason",
    )
    readonly_fields = ("created_at",)
    ordering = ("-created_at",)


@admin.register(MoviePoster)
class MoviePosterAdmin(admin.ModelAdmin):
    list_display = ("movie", "image")
    search_fields = ("movie__name",)

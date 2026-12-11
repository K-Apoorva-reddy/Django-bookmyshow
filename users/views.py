from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from .forms import UserRegisterForm, UserUpdateForm
from django.shortcuts import render, redirect
from django.contrib.auth import login, authenticate, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from movies.models  import Movie , Booking
from django.views.decorators.csrf import ensure_csrf_cookie
from django.db.models import Count
from movies.models import Movie, Booking, Theater
from django.utils import timezone

def home(request):
    today = timezone.localdate()
    now = timezone.now()

    movies = Movie.objects.all().order_by("-id")

    now_showing = Movie.objects.filter(
        theaters__time__gte=now
    ).distinct().order_by("-rating")

    coming_soon = Movie.objects.filter(
        release_date__gt=today
    ).order_by("release_date")

    popular_cinemas = (
        Theater.objects
        .filter(time__gte=now)
        .values("name", "city")
        .annotate(
            show_count=Count("id"),
            movie_count=Count("movie", distinct=True)
        )
        .order_by("-show_count")[:6]
    )

    return render(request, "home.html", {
        "movies": movies,
        "now_showing": now_showing,
        "coming_soon": coming_soon,
        "popular_cinemas": popular_cinemas,
    })
def register(request):
    if request.method == 'POST':
        form = UserRegisterForm(request.POST)

        if form.is_valid():
            form.save()
            username = form.cleaned_data['username']
            password = form.cleaned_data['password1']
            user = authenticate(username=username,password=password)
            if user is not None:
                login(request, user)
                return redirect('profile')
    else:
        form = UserRegisterForm()
    return render(request, 'users/register.html', {'form': form})


@ensure_csrf_cookie
def login_view(request):
    if request.method == 'POST':
        form = AuthenticationForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            return redirect('profile')
    else:
        form = AuthenticationForm()

    return render(request, 'users/login.html', {'form': form})


@login_required
def profile(request):
    bookings = (
        Booking.objects
        .filter(user=request.user)
        .select_related("movie", "theater", "seat")
        .order_by("-reserved_at")
    )

    if request.method == "POST":
        u_form = UserUpdateForm(
            request.POST,
            instance=request.user
        )

        if u_form.is_valid():
            u_form.save()
            return redirect("profile")
    else:
        u_form = UserUpdateForm(instance=request.user)

    return render(
        request,
        "users/profile.html",
        {
            "u_form": u_form,
            "bookings": bookings,
        }
    )



@login_required
def reset_password(request):
    if request.method == 'POST':
        form = PasswordChangeForm(user=request.user,data=request.POST)

        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            return redirect('profile')
    else:
        form = PasswordChangeForm(user=request.user)
        return render(request,'users/reset_password.html',{'form': form})
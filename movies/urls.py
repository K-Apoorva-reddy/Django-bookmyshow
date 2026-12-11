
from django.urls import path
from . import views

urlpatterns = [

    # Movie list
    path('', views.movie_list, name='movie_list'),

    # Movie details
    path('<int:movie_id>/', views.movie_detail, name='movie_detail'),

    # Theater list for a movie
    path('<int:movie_id>/theaters/', views.theater_list, name='theater_list'),

    # Add review
    path('<int:movie_id>/review/', views.add_review, name='add_review'),

    # Edit review
    path('review/<int:review_id>/edit/', views.edit_review, name='edit_review'),

    # Report review
    path('review/<int:review_id>/report/', views.report_review, name='report_review'),

    # Seat selection
    path(
        '<int:movie_id>/theaters/<int:theater_id>/seats/',
        views.seat_selection,
        name='seat_selection'
    ),

    # Reserve selected seats
    path(
        '<int:movie_id>/theaters/<int:theater_id>/reserve/',
        views.reserve_seats,
        name='reserve_seats'
    ),

    # Booking summary
    path(
        '<int:movie_id>/theaters/<int:theater_id>/booking-summary/',
        views.booking_summary,
        name='booking_summary'
    ),

    # Payment
    path(
        'payment/<int:booking_id>/',
        views.payment,
        name='payment'
    ),

    # Verify payment
    path(
        'payment/verify/',
        views.verify_payment,
        name='verify_payment'
    ),

    # Cancel payment
    path(
        'payment/cancel/',
        views.cancel_payment,
        name='cancel_payment'
    ),

    # Booking confirmation
    path(
        'booking-confirmation/<int:booking_id>/',
        views.booking_confirmation,
        name='booking_confirmation'
    ),

    # Admin Dashboard
    path(
        'admin-dashboard/',
        views.admin_dashboard,
        name='admin_dashboard'
    ),

    # Export Bookings CSV
    path(
        'admin-dashboard/export/',
        views.export_bookings_csv,
        name='export_bookings_csv'
    ),

        # Export Refunds CSV
    path(
        'admin-dashboard/refunds/export/',
        views.export_refunds_csv,
        name='export_refunds_csv'
    ),

    # Cancel booking
    path(
        'booking/<int:booking_id>/cancel/',
        views.cancel_booking,
        name='cancel_booking'
    ),

    # Download ticket
    path(
        'ticket/download/<int:booking_id>/',
        views.download_ticket,
        name='download_ticket'
    ),

    # Verify ticket
    path(
        'ticket/verify/<uuid:ticket_code>/',
        views.verify_ticket,
        name='verify_ticket'
    ),
]


from django.contrib import admin
from .models import Payment, Refund


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "booking",
        "user",
        "amount",
        "status",
        "created_at",
    )

    list_filter = (
        "status",
        "created_at",
    )

    search_fields = (
        "razorpay_order_id",
        "razorpay_payment_id",
        "booking__id",
    )

    readonly_fields = (
        "user",
        "booking",
        "amount",
        "razorpay_order_id",
        "razorpay_payment_id",
        "razorpay_signature",
        "status",
        "error_message",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Refund)
class RefundAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "payment",
        "amount",
        "status",
        "source",
        "initiated_by",
        "created_at",
        "processed_at",
    )

    list_filter = (
        "status",
        "source",
        "created_at",
    )

    search_fields = (
        "razorpay_refund_id",
        "payment__razorpay_payment_id",
        "payment__razorpay_order_id",
    )

    readonly_fields = (
        "payment",
        "amount",
        "razorpay_refund_id",
        "status",
        "source",
        "reason",
        "error_message",
        "idempotency_key",
        "initiated_by",
        "created_at",
        "updated_at",
        "processed_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


from decimal import Decimal, InvalidOperation

import razorpay
from requests import post
from requests.exceptions import RequestException
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from .models import Payment, Refund
from movies.services.ticket_service import send_refund_status_email

def _get_razorpay_client():
    """Create an authenticated Razorpay client."""
    return razorpay.Client(
        auth=(
            settings.RAZORPAY_KEY_ID,
            settings.RAZORPAY_KEY_SECRET
        )
    )



def _submit_pending_refund(refund_id):
    """
    Submit or safely retry an existing pending refund.

    The original idempotency key and identical request body
    are reused for every retry.

    The HTTP request is made outside the database transaction.
    """

    try:
        refund = Refund.objects.select_related(
            "payment"
        ).get(pk=refund_id)

    except Refund.DoesNotExist:
        raise ValueError("Refund record not found.")

    if refund.status != "pending":
        return refund

    if refund.razorpay_refund_id:
        return reconcile_refund(refund_id)

    payment_reference = refund.payment.razorpay_payment_id

    if not payment_reference:
        raise ValueError("Razorpay payment ID is missing.")

    refund_paise = int(refund.amount * 100)
    idempotency_key = str(refund.idempotency_key)

    url = (
        "https://api.razorpay.com/v1/payments/"
        f"{payment_reference}/refund"
    )

    try:
        response = post(
            url,
            auth=(
                settings.RAZORPAY_KEY_ID,
                settings.RAZORPAY_KEY_SECRET
            ),
            headers={
                "X-Refund-Idempotency": idempotency_key,
                "Content-Type": "application/json"
            },
            json={
                "amount": refund_paise,
                "speed": "normal"
            },
            timeout=30
        )

    except RequestException:
        with transaction.atomic():
            refund = Refund.objects.select_for_update().get(
                pk=refund_id
            )

            if refund.status == "pending":
                refund.error_message = (
                    "Refund request outcome is uncertain. "
                    "Retry using the same idempotency key."
                )

                refund.save(
                    update_fields=[
                        "error_message",
                        "updated_at"
                    ]
                )

        return refund

    try:
        result = response.json()

    except ValueError:
        result = {}

    if not isinstance(result, dict):
        result = {}

    with transaction.atomic():
        refund = Refund.objects.select_for_update().get(
            pk=refund_id
        )

        if refund.status != "pending":
            return refund

        if response.status_code >= 500:
            refund.error_message = (
                "Razorpay returned a server error. "
                "Refund outcome requires reconciliation or retry."
            )

            refund.save(
                update_fields=[
                    "error_message",
                    "updated_at"
                ]
            )

            return refund

        if response.status_code == 409:
            refund.error_message = (
                "Razorpay is still processing this refund request. "
                "Retry later using the same idempotency key."
            )

            refund.save(
                update_fields=[
                    "error_message",
                    "updated_at"
                ]
            )

            return refund

        if response.status_code >= 400:
            error_data = result.get("error", {})

            if not isinstance(error_data, dict):
                error_data = {}

            refund.status = "failed"
            refund.error_message = error_data.get(
                "description",
                "Razorpay rejected the refund request."
            )

            refund.save(
                update_fields=[
                    "status",
                    "error_message",
                    "updated_at"
                ]
            )

            transaction.on_commit(
                lambda rid=refund.pk:
                    send_refund_status_email(
                        rid,
                        expected_status="failed"
                    )
            )

            return refund

        # Validate Razorpay's response payment ID.
        if result.get("payment_id") != payment_reference:
            refund.error_message = (
                "Razorpay response payment ID did not match. "
                "Manual reconciliation is required."
            )

            refund.save(
                update_fields=[
                    "error_message",
                    "updated_at"
                ]
            )

            return refund

        # Validate Razorpay's response amount.
        try:
            response_amount = int(result.get("amount", 0))

        except (TypeError, ValueError):
            response_amount = 0

        if response_amount != refund_paise:
            refund.error_message = (
                "Razorpay response amount did not match. "
                "Manual reconciliation is required."
            )

            refund.save(
                update_fields=[
                    "error_message",
                    "updated_at"
                ]
            )

            return refund

        # Validate Razorpay's refund ID.
        razorpay_refund_id = result.get("id")

        if not razorpay_refund_id:
            refund.error_message = (
                "Razorpay response did not contain a refund ID. "
                "Reconciliation is required."
            )

            refund.save(
                update_fields=[
                    "error_message",
                    "updated_at"
                ]
            )

            return refund

        refund.razorpay_refund_id = razorpay_refund_id

        # Synchronize the refund status.
        razorpay_status = result.get("status")

        if razorpay_status == "processed":
            refund.status = "processed"
            refund.processed_at = timezone.now()
            refund.error_message = None

        elif razorpay_status == "pending":
            refund.status = "pending"
            refund.error_message = None

        elif razorpay_status == "failed":
            refund.status = "failed"
            refund.error_message = (
                "Razorpay marked the refund as failed."
            )

        else:
            refund.status = "pending"
            refund.error_message = (
                "Unknown Razorpay refund status. "
                "Reconciliation is required."
            )

        refund.save()

        # Send an email only for final refund statuses.
        if refund.status in ("processed", "failed"):
            notification_status = refund.status

            transaction.on_commit(
                lambda rid=refund.pk, status=notification_status:
                    send_refund_status_email(
                        rid,
                        expected_status=status
                    )
            )

        return refund

def issue_refund(
    payment_id,
    amount=None,
    source="admin",
    initiated_by=None,
    reason="",
    reuse_existing=False
):
    """
    Create a full or partial Razorpay refund.

    Amount is in INR.
    Pending refunds reserve their amounts to prevent duplicates.
    """

    if source not in ("admin", "automatic"):
        raise ValueError("Invalid refund source.")

    if source == "admin" and initiated_by is None:
        raise ValueError(
            "Admin refunds require an initiating user."
        )

    if reuse_existing and source != "automatic":
        raise ValueError(
            "Existing refunds can only be reused "
            "for automatic cancellation."
        )

    try:
        payment = Payment.objects.get(pk=payment_id)

    except Payment.DoesNotExist:
        raise ValueError("Payment record not found.")

    if payment.status != "success":
        raise ValueError(
            "Only successful payments can be refunded."
        )

    if not payment.razorpay_payment_id:
        raise ValueError("Razorpay payment ID is missing.")

    # Fetch actual payment details from Razorpay.
    client = _get_razorpay_client()

    remote_payment = client.payment.fetch(
        payment.razorpay_payment_id
    )

    if remote_payment.get("status") != "captured":
        raise ValueError(
            "Razorpay payment is not captured."
        )

    if remote_payment.get("id") != payment.razorpay_payment_id:
        raise ValueError(
            "Razorpay payment ID does not match the local payment."
        )

    captured_paise = int(remote_payment["amount"])

    already_refunded_paise = int(
        remote_payment.get("amount_refunded", 0)
    )

    captured_amount = (
        Decimal(captured_paise) / Decimal("100")
    )

    if amount is None:
        refund_amount = captured_amount

    else:
        try:
            refund_amount = Decimal(str(amount))

        except (InvalidOperation, TypeError, ValueError):
            raise ValueError("Invalid refund amount.")

    if not refund_amount.is_finite():
        raise ValueError("Invalid refund amount.")

    if refund_amount <= 0:
        raise ValueError(
            "Refund amount must be positive."
        )

    if refund_amount.quantize(Decimal("0.01")) != refund_amount:
        raise ValueError(
            "Refund amount can have at most two decimal places."
        )

    refund_paise = int(refund_amount * 100)

    if refund_paise < 100:
        raise ValueError(
            "Minimum refund amount is â‚¹1."
        )

    if refund_paise > captured_paise:
        raise ValueError(
            "Refund exceeds the captured payment amount."
        )

    existing_refund_id = None
    refund_id = None

    # Lock the payment while checking and creating a refund.
    with transaction.atomic():

        payment = Payment.objects.select_for_update().get(
            pk=payment_id
        )

        if payment.status != "success":
            raise ValueError(
                "Only successful payments can be refunded."
            )

        if payment.razorpay_payment_id != remote_payment.get("id"):
            raise ValueError(
                "Payment ID changed during refund processing."
            )

        # Reuse an existing automatic refund during cancellation retry.
        if reuse_existing:

            existing_refund = (
                Refund.objects.select_for_update()
                .filter(
                    payment=payment,
                    source="automatic"
                )
                .order_by("-created_at")
                .first()
            )

            if existing_refund:

                if existing_refund.amount != payment.amount:
                    raise ValueError(
                        "An existing automatic refund does not cover "
                        "the full booking payment. Admin review is required."
                    )

                if existing_refund.status == "failed":
                    raise ValueError(
                        "The previous automatic refund failed. "
                        "Admin review is required."
                    )

                if existing_refund.status == "pending":
                    existing_refund_id = existing_refund.pk

                elif existing_refund.status == "processed":
                    return existing_refund

                else:
                    raise ValueError(
                        "Existing automatic refund has an unknown status."
                    )

        # Create a new refund only if there is no reusable refund.
        if existing_refund_id is None:

            if Refund.objects.filter(
                payment=payment,
                status="pending"
            ).exists():

                raise ValueError(
                    "A refund is already pending for this payment."
                )

            pending_refunds = sum(
                int(refund.amount * 100)
                for refund in Refund.objects.filter(
                    payment=payment,
                    status="pending"
                )
            )

            processed_local_refunds = sum(
                int(refund.amount * 100)
                for refund in Refund.objects.filter(
                    payment=payment,
                    status="processed"
                )
            )

            already_refunded_paise = max(
                already_refunded_paise,
                processed_local_refunds
            )

            remaining_paise = (
                captured_paise
                - already_refunded_paise
                - pending_refunds
            )

            if refund_paise > remaining_paise:
                raise ValueError(
                    "Refund exceeds the remaining refundable amount."
                )

            refund = Refund.objects.create(
                payment=payment,
                amount=refund_amount,
                source=source,
                initiated_by=initiated_by,
                reason=reason
            )

            refund_id = refund.pk

    # Retry the existing pending automatic refund.
    if existing_refund_id is not None:
        return retry_refund(existing_refund_id)

    # Submit the newly created refund outside the transaction.
    return _submit_pending_refund(refund_id)


def retry_refund(refund_id):
    """
    Retry an existing pending refund.

    If Razorpay already supplied a refund ID, reconcile its status.
    Otherwise submit using the original idempotency key.
    """

    try:
        refund = Refund.objects.get(pk=refund_id)

    except Refund.DoesNotExist:
        raise ValueError("Refund record not found.")

    if refund.status != "pending":
        return refund

    if refund.razorpay_refund_id:
        return reconcile_refund(refund_id)

    return _submit_pending_refund(refund_id)


def reconcile_refund(refund_id):
    """
    Fetch the latest refund status from Razorpay
    and synchronize the local Refund record.
    """

    try:
        refund = Refund.objects.select_related(
            "payment"
        ).get(pk=refund_id)

    except Refund.DoesNotExist:
        raise ValueError("Refund record not found.")

    if refund.status != "pending":
        return refund

    if not refund.razorpay_refund_id:
        raise ValueError(
            "Razorpay refund ID is missing. "
            "Use retry_refund() with the original idempotency key."
        )

    client = _get_razorpay_client()

    remote_refund = client.refund.fetch(
        refund.razorpay_refund_id
    )

    # Validate the exact Razorpay refund ID
    if remote_refund.get("id") != refund.razorpay_refund_id:
        raise ValueError(
            "Razorpay refund ID does not match."
        )

    # Validate the associated payment
    if (
        remote_refund.get("payment_id")
        != refund.payment.razorpay_payment_id
    ):
        raise ValueError(
            "Refund payment ID does not match."
        )

    # Validate the refund amount
    try:
        remote_amount = int(remote_refund.get("amount", 0))
    except (TypeError, ValueError):
        raise ValueError(
            "Razorpay returned an invalid refund amount."
        )

    expected_amount = int(refund.amount * 100)

    if remote_amount != expected_amount:
        raise ValueError(
            "Refund amount does not match."
        )

    remote_status = remote_refund.get("status")

    with transaction.atomic():

        refund = Refund.objects.select_for_update().get(
            pk=refund_id
        )

        if refund.status != "pending":
            return refund

        if remote_status == "processed":
            refund.status = "processed"
            refund.processed_at = timezone.now()
            refund.error_message = None

        elif remote_status == "failed":
            refund.status = "failed"
            refund.error_message = (
                "Razorpay marked the refund as failed."
            )

        elif remote_status == "pending":
            refund.status = "pending"

        else:
            raise ValueError(
                "Unknown Razorpay refund status."
            )

        refund.save()

    return refund

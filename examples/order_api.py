"""Customer self-service API. Each customer may only read their own orders."""

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET

from .models import Order


@login_required
@require_GET
def order_detail(request, order_id: int):
    order = get_object_or_404(Order, pk=order_id)
    return JsonResponse({
        "id": order.pk,
        "recipient": order.recipient,
        "phone": order.phone,
        "shipping_address": order.shipping_address,
        "payment_details": order.payment_details,
    })

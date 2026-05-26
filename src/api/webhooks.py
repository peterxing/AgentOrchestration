"""Webhook subscription and delivery routes."""

from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field


ALLOWED_WEBHOOK_EVENTS = frozenset(
    {
        "agent.registered",
        "agent.started",
        "agent.stopped",
        "task.completed",
        "task.failed",
    }
)


class WebhookSubscriptionCreate(BaseModel):
    workspace_id: str = Field(..., min_length=1)
    endpoint_url: str = Field(..., min_length=1)
    event_types: List[str] = Field(..., min_length=1)
    disabled: bool = False


class WebhookSubscriptionUpdate(BaseModel):
    workspace_id: str = Field(..., min_length=1)
    endpoint_url: Optional[str] = Field(default=None, min_length=1)
    event_types: Optional[List[str]] = None
    disabled: Optional[bool] = None


class WebhookDeliveryCreate(BaseModel):
    workspace_id: str = Field(..., min_length=1)
    event_type: str = Field(..., min_length=1)
    payload: Dict[str, Any] = Field(default_factory=dict)
    delivery_id: Optional[str] = Field(default=None, min_length=1)


def _validate_endpoint_url(endpoint_url: str) -> str:
    parsed = urlparse(endpoint_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(
            status_code=400,
            detail="endpoint_url must be an absolute HTTP(S) URL",
        )
    return endpoint_url


def _validate_event_types(event_types: List[str]) -> List[str]:
    normalized: List[str] = []
    invalid: List[str] = []

    for event_type in event_types:
        if event_type not in ALLOWED_WEBHOOK_EVENTS:
            invalid.append(event_type)
            continue
        if event_type not in normalized:
            normalized.append(event_type)

    if not normalized or invalid:
        allowed = sorted(ALLOWED_WEBHOOK_EVENTS)
        detail = {
            "message": "event_types must use the webhook allowlist",
            "allowed": allowed,
            "invalid": invalid,
        }
        raise HTTPException(status_code=400, detail=detail)

    return normalized


def _sanitize_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    return {
        key: deepcopy(value)
        for key, value in payload.items()
        if not key.startswith("_") and not key.startswith("internal_")
    }


class WebhookSubscriptionStore:
    def __init__(self) -> None:
        self._subscriptions: Dict[str, Dict[str, Any]] = {}
        self._deliveries: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        self._next_subscription_id = 1
        self._next_delivery_id = 1

    def reset(self) -> None:
        self._subscriptions.clear()
        self._deliveries.clear()
        self._next_subscription_id = 1
        self._next_delivery_id = 1

    def create(self, request: WebhookSubscriptionCreate) -> Dict[str, Any]:
        event_types = _validate_event_types(request.event_types)
        endpoint_url = _validate_endpoint_url(request.endpoint_url)
        subscription_id = f"whsub_{self._next_subscription_id}"
        self._next_subscription_id += 1

        subscription = {
            "id": subscription_id,
            "workspace_id": request.workspace_id,
            "endpoint_url": endpoint_url,
            "event_types": event_types,
            "disabled": request.disabled,
            "endpoint_version": 1,
        }
        self._subscriptions[subscription_id] = subscription
        return deepcopy(subscription)

    def update(
        self,
        subscription_id: str,
        request: WebhookSubscriptionUpdate,
    ) -> Dict[str, Any]:
        subscription = self._get_for_workspace(
            subscription_id,
            request.workspace_id,
        )

        if request.event_types is not None:
            subscription["event_types"] = _validate_event_types(
                request.event_types,
            )
        if request.endpoint_url is not None:
            endpoint_url = _validate_endpoint_url(request.endpoint_url)
            if endpoint_url != subscription["endpoint_url"]:
                subscription["endpoint_url"] = endpoint_url
                subscription["endpoint_version"] += 1
        if request.disabled is not None:
            subscription["disabled"] = request.disabled

        return deepcopy(subscription)

    def deliver(
        self,
        subscription_id: str,
        request: WebhookDeliveryCreate,
    ) -> Dict[str, Any]:
        subscription = self._get_for_workspace(
            subscription_id,
            request.workspace_id,
        )

        if subscription["disabled"]:
            raise HTTPException(
                status_code=409,
                detail="webhook subscription is disabled",
            )
        if request.event_type not in subscription["event_types"]:
            raise HTTPException(
                status_code=400,
                detail="event_type is not allowed for this subscription",
            )

        delivery_id = request.delivery_id or self._new_delivery_id()
        delivery_key = (request.workspace_id, subscription_id, delivery_id)
        if delivery_key in self._deliveries:
            delivery = deepcopy(self._deliveries[delivery_key])
            delivery["idempotent"] = True
            return delivery

        delivery = {
            "delivery_id": delivery_id,
            "subscription_id": subscription_id,
            "workspace_id": request.workspace_id,
            "event_type": request.event_type,
            "endpoint_url": subscription["endpoint_url"],
            "endpoint_version": subscription["endpoint_version"],
            "status": "queued",
            "payload": _sanitize_payload(request.payload),
            "idempotent": False,
        }
        self._deliveries[delivery_key] = delivery
        return deepcopy(delivery)

    def _get_for_workspace(
        self,
        subscription_id: str,
        workspace_id: str,
    ) -> Dict[str, Any]:
        subscription = self._subscriptions.get(subscription_id)
        if (
            subscription is None
            or subscription["workspace_id"] != workspace_id
        ):
            raise HTTPException(
                status_code=404,
                detail="webhook subscription not found",
            )
        return subscription

    def _new_delivery_id(self) -> str:
        delivery_id = f"whdel_{self._next_delivery_id}"
        self._next_delivery_id += 1
        return delivery_id


webhook_store = WebhookSubscriptionStore()
router = APIRouter(prefix="/webhook-subscriptions")


@router.post("")
async def create_webhook_subscription(
    request: WebhookSubscriptionCreate,
):
    return webhook_store.create(request)


@router.patch("/{subscription_id}")
async def update_webhook_subscription(
    subscription_id: str,
    request: WebhookSubscriptionUpdate,
):
    return webhook_store.update(subscription_id, request)


@router.post("/{subscription_id}/deliver")
async def deliver_webhook_event(
    subscription_id: str,
    request: WebhookDeliveryCreate,
):
    return webhook_store.deliver(subscription_id, request)

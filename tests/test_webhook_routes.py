from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.webhooks import router, webhook_store


AUTH_HEADERS = {"Authorization": "Bearer test-token"}


def setup_function():
    webhook_store.reset()


def make_client():
    app = FastAPI()
    app.include_router(router, prefix="/api/v2")
    return TestClient(app)


def create_subscription(client, workspace_id="ws_a", event_types=None):
    response = client.post(
        "/api/v2/webhook-subscriptions",
        headers=AUTH_HEADERS,
        json={
            "workspace_id": workspace_id,
            "endpoint_url": "https://example.com/webhooks/agent",
            "event_types": event_types or ["agent.started"],
        },
    )
    assert response.status_code == 200
    return response.json()


def test_create_subscription_rejects_unknown_event_type():
    client = make_client()

    response = client.post(
        "/api/v2/webhook-subscriptions",
        headers=AUTH_HEADERS,
        json={
            "workspace_id": "ws_a",
            "endpoint_url": "https://example.com/webhooks/agent",
            "event_types": ["agent.started", "admin.dump"],
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"]["invalid"] == ["admin.dump"]


def test_valid_delivery_sanitizes_internal_payload_fields():
    client = make_client()
    subscription = create_subscription(client)

    response = client.post(
        f"/api/v2/webhook-subscriptions/{subscription['id']}/deliver",
        headers=AUTH_HEADERS,
        json={
            "workspace_id": "ws_a",
            "event_type": "agent.started",
            "delivery_id": "delivery-1",
            "payload": {
                "agent_id": "agent-1",
                "_token": "secret",
                "internal_trace": "trace-1",
            },
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "queued"
    assert data["event_type"] == "agent.started"
    assert data["payload"] == {"agent_id": "agent-1"}


def test_delivery_rejects_wrong_event_and_workspace():
    client = make_client()
    subscription = create_subscription(client)

    wrong_event = client.post(
        f"/api/v2/webhook-subscriptions/{subscription['id']}/deliver",
        headers=AUTH_HEADERS,
        json={
            "workspace_id": "ws_a",
            "event_type": "agent.stopped",
            "payload": {"agent_id": "agent-1"},
        },
    )
    assert wrong_event.status_code == 400

    wrong_workspace = client.post(
        f"/api/v2/webhook-subscriptions/{subscription['id']}/deliver",
        headers=AUTH_HEADERS,
        json={
            "workspace_id": "ws_b",
            "event_type": "agent.started",
            "payload": {"agent_id": "agent-1"},
        },
    )
    assert wrong_workspace.status_code == 404


def test_retry_delivery_is_idempotent():
    client = make_client()
    subscription = create_subscription(client)
    delivery_url = (
        f"/api/v2/webhook-subscriptions/{subscription['id']}/deliver"
    )
    payload = {
        "workspace_id": "ws_a",
        "event_type": "agent.started",
        "delivery_id": "retry-me",
        "payload": {"agent_id": "agent-1"},
    }

    first = client.post(delivery_url, headers=AUTH_HEADERS, json=payload)
    second = client.post(delivery_url, headers=AUTH_HEADERS, json=payload)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["delivery_id"] == second.json()["delivery_id"]
    assert first.json()["idempotent"] is False
    assert second.json()["idempotent"] is True


def test_disabled_subscription_blocks_then_rotated_endpoint_delivers():
    client = make_client()
    subscription = create_subscription(client)
    update_url = f"/api/v2/webhook-subscriptions/{subscription['id']}"

    disabled = client.patch(
        update_url,
        headers=AUTH_HEADERS,
        json={"workspace_id": "ws_a", "disabled": True},
    )
    assert disabled.status_code == 200

    blocked = client.post(
        f"/api/v2/webhook-subscriptions/{subscription['id']}/deliver",
        headers=AUTH_HEADERS,
        json={
            "workspace_id": "ws_a",
            "event_type": "agent.started",
            "payload": {"agent_id": "agent-1"},
        },
    )
    assert blocked.status_code == 409

    rotated = client.patch(
        update_url,
        headers=AUTH_HEADERS,
        json={
            "workspace_id": "ws_a",
            "endpoint_url": "https://hooks.example.net/agents",
            "disabled": False,
        },
    )
    assert rotated.status_code == 200
    assert rotated.json()["endpoint_version"] == 2

    delivered = client.post(
        f"/api/v2/webhook-subscriptions/{subscription['id']}/deliver",
        headers=AUTH_HEADERS,
        json={
            "workspace_id": "ws_a",
            "event_type": "agent.started",
            "payload": {"agent_id": "agent-1"},
        },
    )
    assert delivered.status_code == 200
    assert (
        delivered.json()["endpoint_url"]
        == "https://hooks.example.net/agents"
    )
    assert delivered.json()["endpoint_version"] == 2

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.live import OpenAIService, ServiceError


class ScriptedService:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    async def request(self, key, method, path, **kwargs):
        self.calls.append((path, kwargs))
        result = self.outcomes.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def upload(client, headers, consent=b"synthetic consent"):
    return client.post("/admin/api/voice/create", headers=headers,
        data={"authorized": "true", "language": "zh", "name": "Test owner"},
        files={"consent": ("consent.webm", consent, "audio/webm;codecs=opus"),
               "sample": ("sample.ogg", b"synthetic sample", "audio/ogg")})


def configure(client):
    headers = {"X-Admin-Token": client.app.state.settings.admin_token}
    assert client.put("/admin/api/key", headers=headers,
                      json={"key": "synthetic-secret-for-tests"}).status_code == 200
    return headers


@pytest.mark.asyncio
@pytest.mark.parametrize("status,message,code", [
    (404, "Your organization does not have access to this endpoint.", "custom_voice_organization_access_required"),
    (404, "Endpoint not found.", "custom_voice_access_unavailable"),
    (403, "Missing permission", "permission_denied"),
    (400, "Rejected recording; synthetic-secret-for-tests", "voice_recording_rejected"),
])
async def test_voice_errors_distinguish_org_denial_without_exposing_response(monkeypatch, status, message, code):
    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(status,
        json={"error": {"message": message, "type": "invalid_request_error"}}))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original_client(transport=transport, **kwargs))
    with pytest.raises(ServiceError) as caught:
        await OpenAIService().request("synthetic-secret-for-tests", "POST", "/audio/voice_consents")
    assert caught.value.code == code
    assert caught.value.status == status
    assert "synthetic-secret" not in str(caught.value)


def test_definite_org_denial_can_retry_without_reconciliation(settings):
    service = ScriptedService([
        ServiceError("custom_voice_organization_access_required", status=404),
        {"id": "cons_owner"}, {"id": "voice_owner", "type": "audio_sample"},
    ])
    with TestClient(create_app(settings.root, service=service)) as client:
        headers = configure(client)
        rejected = upload(client, headers)
        assert rejected.status_code == 503
        assert rejected.json()["error"] == "custom_voice_organization_access_required"
        op = json.loads((settings.private/"voice-operation.json").read_text())
        assert op["state"] == "rejected" and op["stage"] == "consent_creation"
        assert client.post("/admin/api/voice/publish", headers=headers).status_code == 409
        retry = upload(client, headers)
        assert retry.status_code == 200 and not retry.json()["published"]
        assert not client.app.state.settings.profile()["voice_published"]
        assert service.calls[1][1]["files"]["recording"][2] == "audio/webm"
        assert "synthetic-secret" not in (settings.private/"voice-operation.json").read_text()


def test_retry_after_voice_rejection_reuses_successful_consent(settings):
    service = ScriptedService([
        {"id": "cons_owner"}, ServiceError("voice_recording_rejected", status=400),
        {"id": "voice_owner", "type": "audio_sample"},
    ])
    with TestClient(create_app(settings.root, service=service)) as client:
        headers = configure(client)
        assert upload(client, headers).json()["error"] == "voice_recording_rejected"
        assert upload(client, headers).status_code == 200
        assert [path for path, _ in service.calls] == ["/audio/voice_consents", "/audio/voices", "/audio/voices"]
        assert service.calls[-1][1]["data"]["consent"] == "cons_owner"


@pytest.mark.parametrize("change", ["key", "consent"])
def test_consent_not_reused_after_key_or_recording_changes(settings, change):
    service = ScriptedService([
        {"id": "cons_old"}, ServiceError("voice_recording_rejected", status=400),
        {"id": "cons_new"}, {"id": "voice_new", "type": "audio_sample"},
    ])
    with TestClient(create_app(settings.root, service=service)) as client:
        headers = configure(client)
        assert upload(client, headers).status_code == 503
        consent = b"synthetic consent"
        if change == "key":
            client.put("/admin/api/key", headers=headers, json={"key": "synthetic-new-project-key"})
        else:
            consent = b"different synthetic consent"
        assert upload(client, headers, consent=consent).status_code == 200
        assert [path for path, _ in service.calls].count("/audio/voice_consents") == 2
        assert service.calls[-1][1]["data"]["consent"] == "cons_new"


@pytest.mark.parametrize("status", [None, 408, 409, 500])
def test_ambiguous_failure_blocks_retry_to_avoid_duplicate_voice(settings, status):
    service = ScriptedService([
        {"id": "cons_owner"}, ServiceError("network_or_response_error", status=status),
    ])
    with TestClient(create_app(settings.root, service=service)) as client:
        headers = configure(client)
        first = upload(client, headers)
        assert first.json()["error"] == "voice_operation_unconfirmed_check_platform"
        second = upload(client, headers)
        assert second.status_code == 409
        assert len(service.calls) == 2
        op = json.loads((settings.private/"voice-operation.json").read_text())
        assert op["state"] == "unknown" and op["consent_id"] == "cons_owner"

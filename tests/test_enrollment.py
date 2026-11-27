import secrets
from datetime import datetime, timezone, timedelta

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app import create_app
from backend.storage import Settings, read_json, write_json
from test_app import client, admin, prepare, FakeLive


def test_no_code_enrollment_requires_owner_approval_and_is_idempotent(client):
    secret = secrets.token_urlsafe(32)
    headers = {'Authorization': 'Bearer '+secret}
    body = {'device_name': 'Mother Android'}
    first = client.post('/api/device/request', headers=headers, json=body)
    assert first.status_code == 200 and first.json()['state'] == 'pending'
    assert client.post('/api/device/request', headers=headers, json=body).json() == first.json()
    assert client.get('/api/status', headers=headers).status_code == 401
    pending = client.get('/admin/api/devices', headers=admin(client))
    assert secret not in pending.text and secret not in client.app.state.settings.devices_file.read_text()
    sid = first.json()['device_id']
    assert client.post('/admin/api/devices/'+sid+'/approve', headers=headers).status_code == 401
    assert client.post('/admin/api/devices/'+sid+'/approve', headers=admin(client)).status_code == 200
    assert client.get('/api/status', headers=headers).status_code == 200
    assert client.post('/api/device/request', headers=headers, json=body).json()['state'] == 'approved'
    assert client.post('/admin/api/devices/'+sid+'/revoke', headers=admin(client)).status_code == 200
    assert client.get('/api/status', headers=headers).status_code == 401
    assert client.post('/api/device/request', headers=headers, json=body).json()['state'] == 'revoked'
    # The old endpoint which generated a visible pairing token has been removed.
    assert client.post('/admin/api/devices', headers=admin(client)).status_code == 405


def test_pending_requests_are_bounded_and_short_credentials_rejected(client):
    assert client.post('/api/device/request', headers={'Authorization': 'Bearer short'}, json={}).status_code == 409
    for _ in range(8):
        assert client.post('/api/device/request', headers={'Authorization': 'Bearer '+secrets.token_urlsafe(32)}, json={}).status_code == 200
    assert client.post('/api/device/request', headers={'Authorization': 'Bearer '+secrets.token_urlsafe(32)}, json={}).status_code == 409


def test_pending_expiry_allows_new_request_but_old_approval_cannot_win(client):
    headers = {'Authorization': 'Bearer '+secrets.token_urlsafe(32)}
    old = client.post('/api/device/request', headers=headers, json={}).json()
    settings = client.app.state.settings
    records = read_json(settings.devices_file)
    next(iter(records.values()))['created_at'] = (datetime.now(timezone.utc)-timedelta(hours=25)).isoformat()
    write_json(settings.devices_file, records)
    assert client.get('/admin/api/devices', headers=admin(client)).json()['devices'][0]['state'] == 'expired'
    assert client.post('/admin/api/devices/'+old['device_id']+'/approve', headers=admin(client)).status_code == 409
    new = client.post('/api/device/request', headers=headers, json={}).json()
    assert new['device_id'] != old['device_id'] and new['state'] == 'pending'
    assert client.post('/admin/api/devices/'+old['device_id']+'/approve', headers=admin(client)).status_code == 409
    assert len(settings.devices()) == 1


def test_authorization_survives_restart_and_new_install_needs_approval(client):
    headers = prepare(client)
    settings = client.app.state.settings
    approved = settings.device(headers['Authorization'][7:])
    recreated = create_app(settings.root, live_factory=FakeLive)
    with TestClient(recreated) as restarted:
        assert restarted.get('/api/status', headers=headers).status_code == 200
        # A second installation using the same display name gets no authority.
        fresh_headers = {'Authorization': 'Bearer '+secrets.token_urlsafe(32)}
        fresh = restarted.post('/api/device/request', headers=fresh_headers, json={'device_name': approved['label']}).json()
        assert fresh['state'] == 'pending'
        assert restarted.get('/api/history', headers=fresh_headers).status_code == 401
        assert restarted.post('/api/sessions', headers=fresh_headers, json={'recording_consent': True, 'identity_disclosed': True}).status_code == 401
    assert Settings(settings.root).device(headers['Authorization'][7:])['id'] == approved['id']


@pytest.mark.parametrize('operation', ['revoke', 'remove_key'])
def test_disabling_access_ends_active_connection(client, operation):
    headers = prepare(client)
    sid = client.post('/api/sessions', headers=headers, json={'recording_consent': True,
        'identity_disclosed': True, 'development_acknowledged': True}).json()['session_id']
    device_id = client.app.state.archive.session(sid)['device']
    with client.websocket_connect('/api/sessions/'+sid+'/live', headers=headers) as ws:
        assert ws.receive_json()['type'] == 'ready'
        if operation == 'revoke':
            assert client.post('/admin/api/devices/'+device_id+'/revoke', headers=admin(client)).status_code == 200
        else:
            assert client.delete('/admin/api/key', headers=admin(client)).status_code == 200
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    expected = 401 if operation == 'revoke' else 200
    assert client.get('/api/sessions/'+sid+'/record', headers=headers).status_code == expected
    assert client.get('/api/sessions/'+sid+'/export', headers=headers).status_code == expected
    assert client.post('/api/sessions/'+sid+'/sync', headers=headers, json={'events': []}).status_code == expected
    assert client.app.state.archive.session(sid)['failure'] == ('device_revoked' if operation == 'revoke' else 'credentials_removed')


def test_record_without_explicit_approved_state_fails_closed(settings):
    token = secrets.token_urlsafe(32)
    settings.enroll(token, 'Legacy Android')
    records = read_json(settings.devices_file)
    next(iter(records.values())).pop('state')
    write_json(settings.devices_file, records)
    assert settings.device(token) is None
    assert settings.enroll(token, 'Legacy Android')['state'] == 'pending'

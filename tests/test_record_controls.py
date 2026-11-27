import io
import json
import zipfile

import pytest

from backend.archive import Archive
from backend.storage import write_json
from test_app import client, admin, prepare


def sample_session(client):
    headers = prepare(client)
    sid = client.post('/api/sessions', headers=headers, json={
        'recording_consent': True, 'identity_disclosed': True,
        'development_acknowledged': True}).json()['session_id']
    archive = client.app.state.archive
    archive.server_event(sid, {'type': 'transcript', 'event_id': 'mother_words',
                              'speaker_role': 'mother', 'text': '我喜欢红茶'})
    archive.server_event(sid, {'type': 'transcript', 'event_id': 'twin_words',
                              'speaker_role': 'ai_twin', 'text': '妈，我记住了。'})
    archive.append(sid, {'type': 'end', 'event_id': 'finished', 'sequence': 1, 'last_sequence': 1}, 'client')
    archive.close_upstream(sid, clean=True)
    return headers, sid, archive


def test_correction_retrieval_revision_forgetting_and_original_export(client):
    headers, sid, archive = sample_session(client)
    device_id = archive.session(sid)['device']
    assert archive.search_conversations(device_id, '红茶')
    url = '/api/sessions/'+sid
    correction = {'target_id': 'mother_words', 'text': '我喜欢绿茶', 'revision': 0}
    assert client.post(url+'/correction', headers=headers, json=correction).status_code == 200
    assert not archive.search_conversations(device_id, '红茶')
    assert archive.search_conversations(device_id, '绿茶')
    assert client.post(url+'/correction', headers=headers, json=correction).status_code == 409
    assert client.post(url+'/correction', headers=headers, json={**correction, 'target_id': 'twin_words'}).status_code == 409
    assert '我喜欢绿茶' in (archive.path(sid)/'conversation.md').read_text()
    assert '我喜欢红茶' in (archive.path(sid)/'events.jsonl').read_text()
    response = client.get(url+'/export', headers=headers)
    with zipfile.ZipFile(io.BytesIO(response.content)) as bundle:
        assert 'conversation.md' in bundle.namelist()
        assert '我喜欢绿茶' in bundle.read('conversation.md').decode()
        assert '我喜欢红茶' in bundle.read('events.jsonl').decode()
        assert 'synthetic-secret' not in b''.join(bundle.read(p) for p in bundle.namelist()).decode()
    assert client.post(url+'/forget-fragment', headers=headers, json={'target_id': 'mother_words'}).status_code == 200
    archive.recover()
    assert not archive.search_conversations(device_id, '绿茶')
    assert (archive.path(sid)/'conversation.md').exists()


def test_delete_is_scoped_idempotent_and_late_replay_cannot_restore(client):
    headers, sid, archive = sample_session(client)
    second = prepare(client)
    url = '/api/sessions/'+sid
    path = archive.path(sid)
    assert client.post(url+'/delete', headers=second, json={'confirmed_session_id': sid}).status_code == 404
    assert client.get(url+'/export', headers=second).status_code == 404
    assert client.post(url+'/delete', headers=headers, json={'confirmed_session_id': 'wrong'}).status_code == 400
    assert client.post(url+'/delete', headers=headers, json={'confirmed_session_id': sid}).json()['deleted']
    assert client.post(url+'/delete', headers=headers, json={'confirmed_session_id': sid}).json()['deleted']
    assert not path.exists()
    assert client.get(url+'/record', headers=headers).status_code == 404
    assert client.post(url+'/sync', headers=headers, json={'events': []}).status_code == 410
    assert client.post(url+'/sync', headers=second, json={'events': []}).status_code == 404
    archive.recover()
    with pytest.raises(PermissionError):
        archive.server_event(sid, {'type': 'transcript', 'speaker_role': 'mother', 'text': '迟到的数据'})
    assert not archive.events(sid)


def test_delete_interrupted_between_tombstone_and_files_recovers(settings, monkeypatch):
    archive = Archive(settings)
    sid = archive.create('mother-device', {})
    path = archive.path(sid)
    import backend.archive as module
    original = module.shutil.rmtree
    monkeypatch.setattr(module.shutil, 'rmtree', lambda path: (_ for _ in ()).throw(OSError('disk failure')))
    with pytest.raises(OSError):
        archive.delete(sid)
    assert path.exists() and archive.was_deleted(sid, 'mother-device')
    with pytest.raises(PermissionError):
        archive.session(sid)
    assert not archive.list_sessions('mother-device')
    monkeypatch.setattr(module.shutil, 'rmtree', original)
    archive.recover()
    assert not path.exists()


def test_owner_updates_auth_expiry_revoke_and_exclusions(client):
    headers = prepare(client)
    update = {'text': '今天已经吃过午饭。', 'valid_hours': 4}
    assert client.put('/admin/api/owner-update', headers=headers, json=update).status_code == 401
    saved = client.put('/admin/api/owner-update', headers=admin(client), json=update).json()
    assert saved['scope'] == 'owner_recent_update'
    settings = client.app.state.settings
    assert settings.owner_update()['text'] == update['text']
    path = settings.memory/'approved/owner-updates.json'
    value = json.loads(path.read_text())
    value['current']['expires_at'] = '2000-01-01T00:00:00+00:00'
    write_json(path, value)
    assert settings.owner_update() is None
    assert client.put('/admin/api/owner-update', headers=admin(client), json={**update, 'text': 'ExcludedCorp 私人内容'}).status_code == 409
    client.put('/admin/api/owner-update', headers=admin(client), json=update)
    client.delete('/admin/api/owner-update', headers=admin(client))
    assert settings.owner_update() is None


def test_session_snapshot_change_rejected_before_provider_call(client):
    headers = prepare(client)
    sid = client.post('/api/sessions', headers=headers, json={'recording_consent': True,
        'identity_disclosed': True, 'development_acknowledged': True}).json()['session_id']
    client.put('/admin/api/profile', headers=admin(client), json={'owner_name': '新称呼', 'development_voice': True})
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect('/api/sessions/'+sid+'/live', headers=headers):
            pass

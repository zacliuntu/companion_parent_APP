import asyncio
import base64
import json
import secrets

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app


class FakeLive:
    instances = []
    def __init__(self):
        self.queue=asyncio.Queue();self.sent=[];self.__class__.instances.append(self)
    async def open(self, key, profile):
        self.profile=profile;return {"type":"session.started"}
    async def send(self, event):
        self.sent.append(event)
        if event["type"]=="session.input_audio.append":
            await self.queue.put({"type":"session.input_transcript.delta","delta":"妈想聊聊春天","start_ms":0,"end_ms":10})
            await self.queue.put({"type":"session.output_transcript.delta","delta":"妈，我听着呢。","start_ms":10,"end_ms":20})
            await self.queue.put({"type":"session.output_audio.delta","delta":event["audio"]})
            await self.queue.put({"type":"session.delegation.created","delegation":{"id":"memory-task","target":"client"}})
        elif event["type"]=="session.close":await self.queue.put({"type":"session.closed"})
    async def receive(self):return await self.queue.get()
    async def close(self):pass


@pytest.fixture
def client(settings):
    app=create_app(settings.root,live_factory=FakeLive)
    with TestClient(app) as client:
        yield client


def admin(client):return {"X-Admin-Token":client.app.state.settings.admin_token}


def prepare(client):
    client.put('/admin/api/key',headers=admin(client),json={'key':'synthetic-secret-for-tests'})
    client.put('/admin/api/profile',headers=admin(client),json={'owner_name':'儿子','development_voice':True})
    headers = {"Authorization": "Bearer " + secrets.token_urlsafe(32)}
    request = client.post('/api/device/request', headers=headers, json={'device_name': 'Test Android'}).json()
    assert client.post('/admin/api/devices/'+request['device_id']+'/approve', headers=admin(client)).status_code == 200
    return headers


def test_admin_auth_secret_redaction_and_validation(client):
    assert client.get('/admin/api/status').status_code==401
    assert client.put('/admin/api/key',headers=admin(client),json={'key':'synthetic-secret-for-tests'}).status_code==200
    status=client.get('/admin/api/status',headers=admin(client))
    assert 'synthetic-secret' not in status.text
    bad=client.put('/admin/api/key',headers=admin(client),json={'key':{'value':'synthetic-secret'}})
    assert bad.status_code==422 and 'synthetic-secret' not in bad.text
    assert client.get('/admin/api/status',headers={**admin(client),'Origin':'https://untrusted.invalid'}).status_code==403
    assert 'frame-ancestors' in status.headers['content-security-policy']


def test_phone_cannot_manage_credentials_or_start_without_consent(client):
    headers=prepare(client)
    assert client.get('/admin/api/status',headers=headers).status_code==401
    assert client.post('/api/sessions',headers=headers,json={'recording_consent':False,'identity_disclosed':True}).status_code==400
    assert client.post('/api/sessions',headers=headers,json={'recording_consent':True,'identity_disclosed':True}).status_code==409
    assert client.get('/api/status').status_code==401


def test_full_media_relay_archive_and_offline_replay(client):
    headers=prepare(client)
    sid=client.post('/api/sessions',headers=headers,json={'recording_consent':True,'identity_disclosed':True,'development_acknowledged':True}).json()['session_id']
    pcm=base64.b64encode(b'\x01\x00'*240).decode()
    input_event={'type':'audio','event_id':'client_1','sequence':1,'audio':pcm}
    with client.websocket_connect('/api/sessions/'+sid+'/live',headers=headers) as ws:
        assert ws.receive_json()['type']=='ready'
        ws.send_json(input_event)
        assert ws.receive_json()['persisted']
        assert ws.receive_json()['speaker_role']=='mother'
        assert ws.receive_json()['speaker_role']=='ai_twin'
        output=ws.receive_json()
        assert output['type']=='audio' and output['audio']==pcm
        # Receipt of output implies the original WAV already exists on the server.
        archive=client.app.state.archive
        assert (archive.path(sid)/'audio/ai_twin'/(output['audio_id']+'.wav')).is_file()
        ws.send_json({'type':'playback','event_id':'client_2','sequence':2,'audio_id':output['audio_id'],'played_ms':10,'state':'played'})
        assert ws.receive_json()['persisted']
        ws.send_json({'type':'stop','event_id':'client_3','sequence':3})
        assert ws.receive_json()['persisted']
        assert ws.receive_json()['type']=='voice_closed'
    sync=client.post('/api/sessions/'+sid+'/sync',headers=headers,json={'events':[input_event,{'type':'end','event_id':'client_4','sequence':4,'last_sequence':4}]}).json()
    assert sync['receipts'][0]['duplicate']
    assert sync['status']['archive_state']=='synced'
    assert len([e for e in FakeLive.instances[-1].sent if e['type']=='session.input_audio.append'])==1
    text=(archive.path(sid)/'conversation.md').read_text()
    assert '母亲' in text and 'AI 分身' in text and 'synthetic-secret' not in text
    assert any(e['type']=='session.commentary.append' for e in FakeLive.instances[-1].sent)
    assert client.get('/api/history',headers=headers).json()['sessions'][0]['id']==sid
    assert 'AI 分身' in client.get('/api/sessions/'+sid+'/record',headers=headers).json()['text']
    assert client.get('/api/sessions/'+sid+'/tracks/mother',headers=headers).content[:4]==b'RIFF'
    assert client.post('/api/sessions/'+sid+'/forget',headers=headers).json()['original_archive_preserved']


def test_other_device_cannot_sync_session(client):
    first=prepare(client); second=prepare(client)
    sid=client.post('/api/sessions',headers=first,json={'recording_consent':True,'identity_disclosed':True,'development_acknowledged':True}).json()['session_id']
    assert client.post('/api/sessions/'+sid+'/sync',headers=second,json={'events':[]}).status_code==404


def test_key_removal_has_no_environment_fallback(client,monkeypatch):
    prepare(client);monkeypatch.setenv('OPENAI_API_KEY','must-not-be-used')
    client.delete('/admin/api/key',headers=admin(client))
    assert not client.app.state.settings.credential_status()['configured']
    assert client.post('/admin/api/key/test',headers=admin(client)).status_code==409


def test_official_voice_reconciliation_requires_confirmation_and_preview(client):
    prepare(client)
    body={'voice_id':'voice_owner_recording','consent_id':'cons_owner_recording','owner_recording_confirmed':False}
    assert client.post('/admin/api/voice/reconcile',headers=admin(client),json=body).status_code==400
    body['owner_recording_confirmed']=True
    result=client.post('/admin/api/voice/reconcile',headers=admin(client),json=body)
    assert result.status_code==200 and result.json()['similarity']=='not_tested'
    profile=client.app.state.settings.profile()
    assert profile['voice_origin']=='recording' and not profile['voice_published']
    assert client.post('/admin/api/voice/preview',headers=admin(client)).status_code==200
    client.put('/admin/api/key',headers=admin(client),json={'key':'rotated-synthetic-key'})
    assert client.post('/admin/api/voice/publish',headers=admin(client)).status_code==409

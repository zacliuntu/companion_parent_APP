import asyncio
import base64
import json
import shutil
import time

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.live import OpenAIService, ServiceError, instructions
from backend.storage import write_json
from backend.voice_design import DEFAULT_SCRIPT, RATE, measure, wav_bytes


def tone(seconds=2, hz=150):
    t = np.arange(int(seconds*RATE))/RATE
    return (np.sin(2*np.pi*hz*t)*9000).astype('<i2').tobytes()


class Service:
    def __init__(self, result=None):
        self.calls = []
        self.result = result or {'id': 'voice_prompt_example', 'type': 'prompt', 'created_at': 123}

    async def request(self, key, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class Live:
    instances = []

    def __init__(self):
        self.queue = asyncio.Queue()
        self.sent = []
        self.profile = None
        self.produced = False
        self.__class__.instances.append(self)

    async def open(self, key, profile):
        self.profile = profile
        return {'type': 'session.started'}

    async def send(self, event):
        self.sent.append(event)
        if event['type'] == 'session.input_audio.append' and not self.produced:
            self.produced = True
            await self.queue.put({'type': 'session.output_transcript.delta', 'delta': DEFAULT_SCRIPT})
            await self.queue.put({'type': 'session.output_audio.delta', 'delta': base64.b64encode(tone()).decode()})
            await self.queue.put({'type': 'session.output_audio.delta', 'delta': base64.b64encode(b'\0'*(RATE*2*4)).decode()})
        if event['type'] == 'session.close':
            await self.queue.put({'type': 'session.closed'})

    async def receive(self):
        return await self.queue.get()

    async def close(self):
        pass


def setup(client):
    h = {'X-Admin-Token': client.app.state.settings.admin_token}
    client.put('/admin/api/key', headers=h, json={'key': 'synthetic-prompt-test-key'})
    return h


def create(client, h, request_id='request-for-first-candidate', **extra):
    body = {'request_id': request_id, 'name': 'Synthetic candidate',
            'prompt': 'A warm adult voice speaking natural Mandarin.', 'script': DEFAULT_SCRIPT, **extra}
    return client.post('/admin/api/voice-design/candidates', headers=h, json=body)


def audition(client, h, candidate):
    r = client.post(f'/admin/api/voice-design/candidates/{candidate}/audition', headers=h)
    assert r.status_code == 200, r.text
    identifier = r.json()['id']
    for _ in range(100):
        state = next(a for a in client.get('/admin/api/voice-design', headers=h).json()['auditions'] if a['id'] == identifier)
        if state['state'] != 'running':
            return state
        time.sleep(.01)
    pytest.fail('audition did not finish')


def feedback(client, h, candidate, item, **extra):
    return client.post(f'/admin/api/voice-design/candidates/{candidate}/feedback', headers=h, json={
        'audition_id': item['id'], 'listened': True, 'script_complete': True, 'acceptable': True,
        'naturalness': 4, 'resemblance': None, 'notes': 'Synthetic evaluation', **extra})


def test_prompt_flow_durable_audio_owner_gate_key_rotation_and_snapshot(settings):
    service = Service()
    with TestClient(create_app(settings.root, service=service, live_factory=Live)) as client:
        h = setup(client)
        candidate = create(client, h).json()
        cid = candidate['id']
        assert candidate['origin'] == 'prompt' and candidate['state'] == 'created'
        assert not client.app.state.settings.profile()['voice_id']
        assert client.post(f'/admin/api/voice-design/candidates/{cid}/select', headers=h).status_code == 409
        item = audition(client, h, cid)
        assert item['state'] == 'complete' and item['upstream_closed_cleanly']
        sound = client.get(f'/admin/api/voice-design/auditions/{item["id"]}/audio', headers=h)
        assert sound.content[:4] == b'RIFF'
        assert client.get(f'/admin/api/voice-design/auditions/{item["id"]}/audio').status_code == 401
        assert 'blob:' in sound.headers['content-security-policy']
        assert item['metrics']['identity_similarity'] == 'not_measured'
        assert Live.instances[-1].profile['voice_id'] == candidate['voice_id']
        assert not Live.instances[-1].profile['development_voice']
        assert feedback(client, h, cid, item, listened=False).status_code == 200
        assert client.post(f'/admin/api/voice-design/candidates/{cid}/select', headers=h).status_code == 409
        feedback(client, h, cid, item)
        assert client.post(f'/admin/api/voice-design/candidates/{cid}/select', headers=h).status_code == 200
        profile = client.app.state.settings.profile()
        assert profile['voice_origin'] == 'prompt' and not profile['voice_published'] and not profile['consent_id']
        assert client.post('/admin/api/voice/publish', headers=h).status_code == 200
        device = {'Authorization': 'Bearer '+'synthetic-device-credential-'+'x'*32}
        enrollment = client.post('/api/device/request', headers=device, json={}).json()
        client.post('/admin/api/devices/'+enrollment['device_id']+'/approve', headers=h)
        body = {'recording_consent': True, 'identity_disclosed': True}
        assert client.post('/api/sessions', headers=device, json=body).status_code == 409
        sid = client.post('/api/sessions', headers=device, json={**body, 'approximate_voice_acknowledged': True}).json()['session_id']
        row = client.app.state.archive.session(sid, enrollment['device_id'])
        snapshot = json.loads(row['snapshot'])
        assert snapshot['voice_origin'] == 'prompt' and snapshot['voice_candidate_id'] == cid
        assert client.get('/api/status', headers=device).json()['voice_origin'] == 'prompt'
        client.put('/admin/api/key', headers=h, json={'key': 'synthetic-rotated-key'})
        assert client.post('/admin/api/voice/publish', headers=h).status_code == 409
        assert client.post(f'/admin/api/voice-design/candidates/{cid}/select', headers=h).status_code == 409
        fresh = audition(client, h, cid)
        feedback(client, h, cid, fresh)
        assert client.post(f'/admin/api/voice-design/candidates/{cid}/select', headers=h).status_code == 200
        assert client.post('/admin/api/voice/publish', headers=h).status_code == 200


def test_prompt_request_idempotence_survives_restart(settings):
    service = Service()
    with TestClient(create_app(settings.root, service=service)) as client:
        h = setup(client)
        first = create(client, h).json()
        assert create(client, h).json()['id'] == first['id']
        assert create(client, h, prompt='A different adult voice description.').status_code == 409
    with TestClient(create_app(settings.root, service=service)) as client:
        assert create(client, h).json()['id'] == first['id']
        assert len(service.calls) == 1
        assert client.get('/admin/api/voice-design', headers=h).json()['candidates'][0]['id'] == first['id']


@pytest.mark.parametrize('status,state', [(400,'rejected'), (404,'rejected'), (429,'rejected'), (None,'unknown'), (500,'unknown')])
def test_creation_failure_classification_and_manual_reconciliation(settings, status, state):
    service = Service(ServiceError('voice_prompt_rejected', status=status))
    with TestClient(create_app(settings.root, service=service)) as client:
        h = setup(client)
        candidate = create(client, h).json()
        assert candidate['state'] == state
        assert not client.app.state.settings.profile()['voice_id']
        service.result = {'id':'voice_recovered', 'type':'prompt'}
        new = create(client, h, request_id='request-for-second-candidate')
        if state == 'unknown':
            assert new.status_code == 409 and len(service.calls) == 1
            path = f'/admin/api/voice-design/candidates/{candidate["id"]}/reconcile'
            assert client.post(path, headers=h, json={'platform_checked': False}).status_code == 409
            assert client.post(path, headers=h, json={'platform_checked': True, 'voice_id': 'voice_recovered'}).status_code == 200
            assert client.post(f'/admin/api/voice-design/candidates/{candidate["id"]}/select', headers=h).status_code == 409
        else:
            assert new.json()['state'] == 'created'


def test_reference_analysis_is_local_and_not_sent_to_provider(settings):
    if not shutil.which('ffmpeg'):
        pytest.skip('FFmpeg not installed')
    service = Service()
    with TestClient(create_app(settings.root, service=service)) as client:
        h = setup(client)
        recording = wav_bytes(tone(6, hz=150))
        files = {'recording': ('private-reference.wav', recording, 'audio/wav')}
        assert client.post('/admin/api/voice-design/reference', headers=h, files=files).status_code == 400
        result = client.post('/admin/api/voice-design/reference', headers=h, files=files, data={'owner_confirmed':'true'})
        assert result.status_code == 200, result.text
        reference = result.json()
        assert abs(reference['metrics']['pitch_hz_estimate']['median']-150) < 3
        create(client, h, reference_id=reference['id'])
        method, path, kwargs = service.calls[0]
        assert method == 'POST' and path == '/audio/voices'
        assert set(kwargs) == {'json'}
        assert set(kwargs['json']) == {'type','name','prompt','model','script_hint'}
        assert reference['id'] not in json.dumps(kwargs)
        folder = settings.private/'voice-calibration/references'
        assert (folder/(reference['id']+'.original')).read_bytes() == recording
        assert (folder/(reference['id']+'.wav')).stat().st_mode & 0o777 == 0o600
        assert not list(settings.memory.rglob('*.wav'))
        assert client.get('/admin/api/voice-design/unknown/'+reference['id']+'/audio', headers=h).status_code == 404
        bad = client.post('/admin/api/voice-design/reference', headers=h, files={'recording': ('bad.wav', b'bad', 'audio/wav')}, data={'owner_confirmed':'true'})
        assert bad.status_code == 400


def test_silence_not_reported_as_pitch_or_identity_match():
    result = measure(b'\0'*(RATE*2*5))
    assert result['pitch_hz_estimate'] is None
    assert result['identity_similarity'] == 'not_measured' and 'quiet' in result['warnings']


def test_failed_live_audition_never_binds_or_publishes(settings):
    class Denied(Live):
        async def open(self, key, profile):
            raise ServiceError('voice_session_error')
    with TestClient(create_app(settings.root, service=Service(), live_factory=Denied)) as client:
        h = setup(client)
        cid = create(client, h).json()['id']
        item = audition(client, h, cid)
        assert item['state'] == 'failed'
        assert feedback(client, h, cid, item).status_code == 409
        assert not client.app.state.settings.profile()['voice_id']


def test_interrupted_jobs_and_uncertain_creation_recovered_on_restart(settings):
    root = settings.private/'voice-calibration'
    write_json(root/'auditions'/('a'*32+'.json'), {'id':'a'*32,'state':'running','created_at':'2026-01-01'})
    write_json(root/'candidates'/('b'*32+'.json'), {'id':'b'*32,'state':'creating','created_at':'2026-01-01'})
    with TestClient(create_app(settings.root)) as client:
        data = client.get('/admin/api/voice-design', headers={'X-Admin-Token':settings.admin_token}).json()
        assert data['auditions'][0]['state'] == 'interrupted'
        assert data['candidates'][0]['state'] == 'unknown'


@pytest.mark.asyncio
async def test_prompt_errors_not_misreported_as_recording_permission(monkeypatch):
    original = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(404, json={'error':{'message':'Your organization does not have access to this endpoint.'}}))
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kwargs: original(transport=transport, **kwargs))
    with pytest.raises(ServiceError) as result:
        await OpenAIService().request('synthetic-key','POST','/audio/voices',json={'type':'prompt'})
    assert result.value.code == 'prompt_voice_access_unavailable'


def test_prompt_description_in_live_context_without_claiming_clone():
    text = instructions({'owner_name':'儿子','address':'妈','voice_origin':'prompt','voice_prompt':'A warm adult voice.'})
    assert 'A warm adult voice.' in text and '不能称为本人录音复刻' in text

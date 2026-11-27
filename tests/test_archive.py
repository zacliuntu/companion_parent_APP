import base64
import json
import wave
import io

import pytest

from backend.archive import Archive


def event(sequence, kind="audio", **kw):
    if kind == "audio":
        kw.setdefault("audio", base64.b64encode(b'\x01\x02'*240).decode())
    return {"event_id": "test_"+str(sequence), "sequence": sequence, "type": kind, **kw}


def test_audio_roles_raw_bytes_receipts_and_replay(settings):
    a = Archive(settings);sid = a.create("mother-device", {})
    first = event(1, speaker_role="ai_twin")
    assert not a.append(sid, first, "client")["duplicate"]
    assert a.append(sid, first, "client")["duplicate"]
    records = a.events(sid)
    assert len(records) == 1 and records[0]["speaker_role"] == "mother"
    with wave.open(str(a.path(sid)/records[0]["audio_path"]), 'rb') as w:
        assert w.readframes(w.getnframes()) == b'\x01\x02'*240
    assert (a.path(sid)/"audio/manifest.jsonl").exists()
    with pytest.raises(ValueError):
        a.append(sid, {**first, "audio": "AAAA"}, "client")


def test_archive_never_confuses_saved_with_played_or_complete(settings):
    a = Archive(settings);sid = a.create("mother-device", {})
    a.append(sid, event(1), "client")
    a.server_event(sid, {"type":"audio", "event_id":"output_a", "audio":base64.b64encode(b'\x01\x00'*240).decode()})
    a.server_event(sid, {"type":"transcript", "speaker_role":"ai_twin", "text":"妈，我听着呢。"})
    a.append(sid, event(3, "end", last_sequence=3), "client")
    a.close_upstream(sid, clean=True)
    assert a.status(sid)["client_gaps"] == [2]
    assert a.status(sid)["archive_state"] == "pending_sync"
    a.append(sid, event(2, "playback", audio_id="output_a", played_ms=10, state="played"), "client")
    assert a.status(sid)["archive_state"] == "synced"


def test_unknown_playback_is_incomplete(settings):
    a = Archive(settings);sid = a.create("mother-device", {})
    a.server_event(sid, {"type":"audio", "event_id":"output_a", "audio":base64.b64encode(b'\x00\x00'*240).decode()})
    a.append(sid, event(1, "playback", audio_id="output_a", played_ms=None, state="unknown"), "client")
    a.append(sid, event(2, "end", last_sequence=2), "client");a.close_upstream(sid, clean=True)
    assert a.status(sid)["archive_state"] == "incomplete"


def test_missing_output_text_cannot_be_claimed_fully_saved(settings):
    a = Archive(settings);sid = a.create("mother-device", {})
    a.server_event(sid, {"type":"audio", "event_id":"output_a", "audio":base64.b64encode(b'\x01\x00'*240).decode()})
    a.append(sid, event(1, "playback", audio_id="output_a", played_ms=10, state="played"), "client")
    a.append(sid, event(2, "end", last_sequence=2), "client");a.close_upstream(sid, clean=True)
    assert a.status(sid)["output_text_audio_mismatch"]
    assert a.status(sid)["archive_state"] == "incomplete"


def test_text_persistence_failure_does_not_ack_then_retries(settings, monkeypatch):
    a = Archive(settings);sid = a.create("mother-device", {})
    real = a.render
    monkeypatch.setattr(a, "render", lambda sid: (_ for _ in ()).throw(OSError("disk full")))
    entry = event(1, "transcript", speaker_role="mother", text="今天想和你聊聊")
    with pytest.raises(OSError):
        a.append(sid, entry, "server")
    assert a.events(sid) == []
    monkeypatch.setattr(a, "render", real)
    a.append(sid, entry, "server")
    assert "母亲" in (a.path(sid)/"conversation.md").read_text()
    assert "今天想和你聊聊" in (a.path(sid)/"conversation.md").read_text()


def test_session_ownership_and_restart(settings):
    a = Archive(settings);sid = a.create("mother-device", {})
    with pytest.raises(PermissionError):
        a.session(sid, "other-device")
    a.recover()
    assert a.status(sid)["archive_state"] == "incomplete"


@pytest.mark.parametrize("bad", [event(1,"transcript",speaker_role="ai_twin",text="spoof"),
    event(1,"audio",audio="AA=="), event(1,"playback",audio_id="absent",played_ms=1,state="played"),
    event(1,"end",last_sequence=5)])
def test_rejects_invalid_client_records(settings, bad):
    a=Archive(settings);sid=a.create("mother-device",{})
    with pytest.raises(ValueError):
        a.append(sid,bad,"client")


def test_recovery_replays_durable_journal_and_keeps_idempotency(settings, monkeypatch):
    a=Archive(settings);sid=a.create('mother-device',{})
    real=a.render
    monkeypatch.setattr(a,'render',lambda sid: (_ for _ in ()).throw(OSError('interrupted')))
    record=event(1,'transcript',speaker_role='mother',text='家里春天花开了')
    with pytest.raises(OSError):a.append(sid,record,'server')
    monkeypatch.setattr(a,'render',real);a.recover()
    assert a.events(sid)[0]['text']=='家里春天花开了'
    assert a.append(sid,record,'server')['duplicate']


def test_track_preserves_pcm_and_forget_does_not_delete_source(settings):
    a=Archive(settings);sid=a.create('mother-device',{})
    a.append(sid,event(1),'client');a.append(sid,event(2),'client')
    a.server_event(sid,{'type':'transcript','speaker_role':'mother','text':'今年想一起看花'})
    a.append(sid,event(3,'end',last_sequence=3),'client');a.close_upstream(sid,clean=True)
    with wave.open(io.BytesIO(b''.join(a.track(sid,'mother'))),'rb') as audio:
        assert audio.readframes(audio.getnframes())==b'\x01\x02'*480
    assert a.search_conversations('mother-device','一起看花')
    assert not a.search_conversations('another-device','一起看花')
    a.forget(sid)
    assert not a.search_conversations('mother-device','一起看花')
    assert '今年想一起看花' in (a.path(sid)/'conversation.md').read_text()

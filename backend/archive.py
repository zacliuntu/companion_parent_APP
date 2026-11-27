from __future__ import annotations

import base64
import io
import json
import os
import re
import shutil
import sqlite3
import struct
import uuid
import wave
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from .storage import Settings, atomic, digest, now, write_json


class Archive:
    """ACK only after files, journal, derived text and transaction are durable."""
    def __init__(self, settings: Settings):
        self.s = settings
        self.db = sqlite3.connect(settings.private / "archive.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY, path TEXT NOT NULL, device TEXT NOT NULL, created TEXT NOT NULL,
            ended INTEGER DEFAULT 0, expected INTEGER, upstream_closed INTEGER DEFAULT 0,
            failure TEXT, snapshot TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS events (
            session TEXT, id TEXT, producer TEXT, sequence INTEGER, hash TEXT, body TEXT,
            PRIMARY KEY(session,id), UNIQUE(session,producer,sequence));
          CREATE TABLE IF NOT EXISTS deleted_sessions (
            id TEXT PRIMARY KEY, path TEXT NOT NULL, deleted_at TEXT NOT NULL, device TEXT);
        ''')
        self.db.commit()
        if "retrieval_disabled" not in {r[1] for r in self.db.execute("PRAGMA table_info(sessions)")}:
            self.db.execute("ALTER TABLE sessions ADD COLUMN retrieval_disabled INTEGER DEFAULT 0")
            self.db.commit()
        if "device" not in {r[1] for r in self.db.execute("PRAGMA table_info(deleted_sessions)")}:
            self.db.execute("ALTER TABLE deleted_sessions ADD COLUMN device TEXT")
            self.db.commit()

    def was_deleted(self, sid, device):
        return bool(self.db.execute("SELECT 1 FROM deleted_sessions WHERE id=? AND device=?", (sid, device)).fetchone())

    def create(self, device: str, snapshot: dict):
        sid = str(uuid.uuid4())
        relative = "conversations/mother/" + datetime.now(timezone.utc).strftime("%Y/%m/%d/") + sid
        path = self.s.memory / relative
        path.mkdir(parents=True, mode=0o700)
        (path / "audio/mother").mkdir(parents=True, mode=0o700)
        (path / "audio/ai_twin").mkdir(parents=True, mode=0o700)
        write_json(path / "session.json", {"session_id": sid, "created_at": now(), "device_id": device,
                   "roles": {"mother": "母亲", "ai_twin": "AI 分身"}, "identity": self.s.identity,
                   "configuration": snapshot})
        with self.db:
            self.db.execute("INSERT INTO sessions(id,path,device,created,snapshot) VALUES(?,?,?,?,?)",
                            (sid, relative, device, now(), json.dumps(snapshot)))
        self.render(sid)
        return sid

    def session(self, sid: str, device=None):
        if self.db.execute("SELECT 1 FROM deleted_sessions WHERE id=?", (sid,)).fetchone():
            raise PermissionError("会话已删除")
        row = self.db.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if not row or (device is not None and row["device"] != device):
            raise PermissionError("会话不可访问")
        return dict(row)

    def path(self, sid):
        p = self.s.memory / self.session(sid)["path"]
        if not p.resolve().is_relative_to(self.s.memory.resolve()):
            raise ValueError("无效档案位置")
        return p

    def events(self, sid):
        return [json.loads(r[0]) for r in self.db.execute(
            "SELECT body FROM events WHERE session=? ORDER BY rowid", (sid,))]

    def list_sessions(self, device):
        return [dict(r) for r in self.db.execute(
            "SELECT id,created,ended,failure,retrieval_disabled FROM sessions WHERE device=? AND id NOT IN (SELECT id FROM deleted_sessions) ORDER BY created DESC LIMIT 100", (device,))]

    def transcripts(self, sid, retrieval=False):
        records = {}
        forgotten = set()
        for event in self.events(sid):
            if event["type"] == "transcript":
                records[event["event_id"]] = {**event, "revision": 0}
            elif event["type"] == "correction" and event["target_id"] in records:
                records[event["target_id"]].update(text=event["text"], revision=event["revision"],
                    corrected_at=event["received_at"], correction_id=event["event_id"])
            elif event["type"] == "memory_forget":
                forgotten.add(event["target_id"])
        return [{**e, "retrieval_disabled": eid in forgotten} for eid, e in records.items()
                if not retrieval or eid not in forgotten]

    def correct(self, sid, target, text, revision):
        self.session(sid)
        found = next((e for e in self.transcripts(sid) if e["event_id"] == target), None)
        if not found or found["speaker_role"] != "mother" or found["revision"] != revision:
            raise ValueError("不存在的母亲转写或过期修订")
        if not text.strip() or len(text) > 20000:
            raise ValueError("更正文本无效")
        return self.server_event(sid, {"type": "correction", "target_id": target, "text": text,
                                      "revision": revision+1, "speaker_role": "mother"})

    def forget_fragment(self, sid, target):
        if not any(e["event_id"] == target for e in self.transcripts(sid)):
            raise ValueError("转写不存在")
        return self.server_event(sid, {"type": "memory_forget", "target_id": target})

    def delete(self, sid):
        row = self.session(sid)
        # Commit the tombstone before removing anything. Late archive retries and
        # restarts cannot resurrect data, including after a partial filesystem error.
        with self.db:
            self.db.execute("INSERT INTO deleted_sessions(id,path,deleted_at,device) VALUES(?,?,?,?)", (sid, row["path"], now(), row["device"]))
        self.purge_deleted()

    def purge_deleted(self):
        for row in self.db.execute("SELECT id,path FROM deleted_sessions").fetchall():
            path = self.s.memory/row["path"]
            if not path.resolve().is_relative_to((self.s.memory/"conversations/mother").resolve()):
                raise ValueError("无效删除位置")
            if path.exists():
                shutil.rmtree(path)
            with self.db:
                self.db.execute("DELETE FROM events WHERE session=?", (row["id"],))
                self.db.execute("DELETE FROM sessions WHERE id=?", (row["id"],))
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def export(self, sid):
        self.render(sid)
        path = self.path(sid)
        output = tempfile.TemporaryFile(dir=self.s.private)
        try:
            with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as bundle:
                for source in sorted(path.rglob('*')):
                    if source.is_file() and not source.is_symlink() and source.resolve().is_relative_to(path.resolve()):
                        bundle.write(source, str(source.relative_to(path)))
            output.seek(0)
            return output
        except BaseException:
            output.close()
            raise

    def track(self, sid, role):
        if role not in ('mother', 'ai_twin'):
            raise ValueError("invalid role")
        events = [e for e in self.events(sid) if e["type"] == "audio" and e["speaker_role"] == role]
        total = sum(e["pcm_bytes"] for e in events)
        if total > 2_000_000_000:
            raise ValueError("track too large")
        yield struct.pack('<4sI4s4sIHHIIHH4sI', b'RIFF', 36+total, b'WAVE', b'fmt ', 16,
                          1, 1, 24000, 48000, 2, 16, b'data', total)
        for event in events:
            with wave.open(str(self.path(sid)/event["audio_path"]), 'rb') as audio:
                while chunk := audio.readframes(24000):
                    yield chunk

    def forget(self, sid):
        with self.db:
            self.db.execute("UPDATE sessions SET retrieval_disabled=1 WHERE id=?", (sid,))

    def search_conversations(self, device, query, allow_text=lambda text: True):
        terms = set(re.findall(r"[a-zA-Z0-9]{2,}", query.lower()))
        chinese = ''.join(re.findall(r"[\u4e00-\u9fff]+", query))
        terms.update(chinese[i:i+2] for i in range(len(chinese)-1))
        hits = []
        sessions = self.db.execute("SELECT id FROM sessions WHERE device=? AND retrieval_disabled=0 AND ended=1 AND id NOT IN (SELECT id FROM deleted_sessions) ORDER BY created DESC LIMIT 100", (device,)).fetchall()
        for session in sessions:
            records = self.transcripts(session[0], retrieval=True)
            all_text = ''.join(e.get("text", "") for e in self.events(session[0]) if e["type"] in ("transcript", "correction"))
            if not allow_text(all_text):
                continue
            for event in records:
                score = sum(term in event["text"].lower() for term in terms)
                if score:
                    hits.append({"source": "app-conversation/"+session[0]+"/"+event["event_id"],
                        "text": event["text"][:1100], "speaker_role": event["speaker_role"], "score": score,
                        "provenance": "母亲与 AI 在 APP 内的交流，不是儿子本人亲历或已读"})
        return sorted(hits, key=lambda x: x["score"], reverse=True)[:3]

    def append(self, sid: str, event: dict, producer: str):
        self.session(sid)
        event = dict(event)
        eid = event.get("event_id", "")
        seq = event.get("sequence")
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", eid) or not isinstance(seq, int) or not 1 <= seq <= 200000:
            raise ValueError("无效事件标识")
        raw_hash = digest(json.dumps(event, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode())
        old = self.db.execute("SELECT hash FROM events WHERE session=? AND id=?", (sid, eid)).fetchone()
        if old:
            if old[0] != raw_hash:
                raise ValueError("重复事件内容不一致")
            if event["type"] in ("transcript", "correction", "memory_forget", "end"):
                self.render(sid)
            return {"event_id": eid, "scope": event["type"], "persisted": True, "duplicate": True}
        conflict = self.db.execute("SELECT id FROM events WHERE session=? AND producer=? AND sequence=?",
                                   (sid, producer, seq)).fetchone()
        if conflict:
            raise ValueError("生产者序号冲突")
        kind = event.get("type")
        if producer == "client" and kind not in ("audio", "playback", "stop", "end", "interrupt", "mute"):
            raise ValueError("客户端事件类型无效")
        event["producer_id"] = producer
        event["received_at"] = now()
        event["schema_version"] = 1
        event["request_sha256"] = raw_hash
        path = self.path(sid)
        if kind == "audio":
            role = "mother" if producer == "client" else "ai_twin"
            pcm = base64.b64decode(event.pop("audio"), validate=True)
            if not pcm or len(pcm) % 2 or len(pcm) > 48000:
                raise ValueError("音频必须为至多一秒的 24kHz PCM16 单声道")
            wav = io.BytesIO()
            with wave.open(wav, "wb") as f:
                f.setnchannels(1); f.setsampwidth(2); f.setframerate(24000); f.writeframes(pcm)
            relative = f"audio/{role}/{eid}.wav"
            atomic(path / relative, wav.getvalue())
            event.update(speaker_role=role, audio_path=relative, pcm_sha256=digest(pcm),
                         pcm_bytes=len(pcm), duration_ms=len(pcm)/48, sample_rate=24000)
        elif kind == "transcript":
            if producer != "server" or event.get("speaker_role") not in ("mother", "ai_twin"):
                raise ValueError("转写角色只能由后台确定")
            if len(event.get("text", "")) > 20000:
                raise ValueError("转写过长")
        elif kind == "playback":
            target = self.db.execute("SELECT body FROM events WHERE session=? AND id=?", (sid, event.get("audio_id"))).fetchone()
            audio = json.loads(target[0]) if target else {}
            played = event.get("played_ms")
            unknown = event.get("state") == "unknown" and played is None
            valid = isinstance(played, (int, float)) and not isinstance(played, bool) and 0 <= played <= audio.get("duration_ms", 0) + 1
            if (audio.get("speaker_role") != "ai_twin" or audio.get("type") != "audio"
                    or not (unknown or valid)
                    or event.get("state") not in ("played", "interrupted", "not_played", "unknown")):
                raise ValueError("播放回报不匹配")
        elif kind == "end" and event.get("last_sequence") != seq:
            raise ValueError("结束清单序号不匹配")
        # Recovery journal is independent of the private index; retries may repeat
        # a journal line after a failed transaction. Consumers deduplicate event_id.
        with (path / "events.jsonl").open("ab") as f:
            os.chmod(f.name, 0o600)
            if f.tell():
                with (path/"events.jsonl").open('rb') as previous:
                    previous.seek(-1, 2)
                    if previous.read(1) != b'\n':
                        f.write(b'\n')
            f.write((json.dumps(event, ensure_ascii=False) + '\n').encode()); f.flush(); os.fsync(f.fileno())
        if kind == "audio":
            with (path / "audio/manifest.jsonl").open("ab") as f:
                os.chmod(f.name, 0o600)
                f.write((json.dumps(event, ensure_ascii=False) + '\n').encode()); f.flush(); os.fsync(f.fileno())
        with self.db:
            self.db.execute("INSERT INTO events VALUES(?,?,?,?,?,?)", (sid, eid, producer, seq, raw_hash,
                                                                     json.dumps(event, ensure_ascii=False)))
            if kind == "end":
                self.db.execute("UPDATE sessions SET ended=1, expected=? WHERE id=?", (seq, sid))
            if kind in ("transcript", "correction", "memory_forget"):
                self.render(sid)  # failure rolls back; caller must not ACK
        if kind == "end":
            self.render(sid)
        return {"event_id": eid, "scope": kind, "persisted": True, "duplicate": False}

    def server_event(self, sid, event):
        maximum = self.db.execute("SELECT COALESCE(MAX(sequence),0) FROM events WHERE session=? AND producer='server'", (sid,)).fetchone()[0]
        return self.append(sid, {**event, "event_id": event.get("event_id", "s_" + uuid.uuid4().hex), "sequence": maximum+1}, "server")

    def close_upstream(self, sid, clean=False, failure=None):
        with self.db:
            self.db.execute("UPDATE sessions SET upstream_closed=?,failure=? WHERE id=?", (int(clean), failure, sid))
        self.render(sid)

    def status(self, sid):
        row = self.session(sid)
        events = self.events(sid)
        seq = {e["sequence"] for e in events if e["producer_id"] == "client"}
        expected = row["expected"]
        gaps = [i for i in range(1, (expected or max(seq, default=0))+1) if i not in seq]
        audio = {e["event_id"] for e in events if e["type"] == "audio" and e["speaker_role"] == "ai_twin"}
        playback = {e["audio_id"]: e for e in events if e["type"] == "playback"}
        played = {key for key, e in playback.items() if e["state"] != "unknown"}
        missing_playback = sorted(audio-played)
        playback_unknown = any(e["state"] == "unknown" for e in playback.values())
        # An output audio stream without any output transcript cannot claim that
        # both text and audio were saved. Input silence need not produce text.
        output_text = any(e["type"] == "transcript" and e["speaker_role"] == "ai_twin" and e["text"].strip() for e in events)
        output_mismatch = bool(row["upstream_closed"] and bool(audio) != output_text)
        synced = bool(row["ended"] and row["upstream_closed"] and not gaps and not missing_playback and not row["failure"] and not output_mismatch)
        return {"session_id": sid, "archive_state": "incomplete" if row["failure"] or playback_unknown or output_mismatch else "synced" if synced else "pending_sync",
                "client_gaps": gaps, "missing_playback": missing_playback, "ended": bool(row["ended"]),
                "upstream_finalized": bool(row["upstream_closed"]), "output_text_audio_mismatch": output_mismatch, "failure": row["failure"]}

    def render(self, sid):
        path = self.path(sid)
        events = self.events(sid)
        effective = {e["event_id"]: e for e in self.transcripts(sid)}
        text = [f"# 母亲与 AI 分身的对话\n\n会话：{sid}\n\n转写片段按接收顺序保存；音频时间为近似区间，原音分轨保留。\n"]
        for event in events:
            if event["type"] == "transcript":
                current = effective[event["event_id"]]
                label = "母亲" if event["speaker_role"] == "mother" else "AI 分身"
                text.append(f"\n## {event['sequence']} · {label} · {event['received_at']}\n\n"
                            f"消息：{event['event_id']}；音频区间：{event.get('start_ms', '?')}–{event.get('end_ms', '?')} ms\n\n{current['text']}\n")
                if current["revision"]:
                    text.append(f"\n更正版本：{current['revision']} · {current['corrected_at']}；原始转写保留在 events.jsonl，原音不变。\n")
                if current["retrieval_disabled"]:
                    text.append("\n此条记录已停止用于记忆检索。\n")
        atomic(path / "conversation.md", ''.join(text).encode())
        self.write_manifest(sid)

    def write_manifest(self, sid):
        events = self.events(sid)
        write_json(self.path(sid)/"audio/manifest.json", {"format": "wav/pcm_s16le", "rate": 24000,
             "audio": [e for e in events if e["type"] == "audio"],
             "playback": [e for e in events if e["type"] == "playback"], "status": self.status(sid)})

    def recover(self):
        self.purge_deleted()
        # Replay fully written journal events after a crash between file fsync and
        # index commit. Raw source hashes make later client retries idempotent.
        for row in self.db.execute("SELECT id FROM sessions").fetchall():
            sid = row[0]
            journal = self.path(sid)/"events.jsonl"
            if not journal.exists():
                continue
            for line in journal.read_text(errors='replace').splitlines():
                try:
                    event = json.loads(line)
                    if not event.get("request_sha256"):
                        continue
                    if event["type"] == "audio":
                        path = self.path(sid)/event["audio_path"]
                        if not path.resolve().is_relative_to(self.path(sid).resolve()):
                            raise ValueError("invalid audio path")
                        with wave.open(str(path), 'rb') as audio:
                            if digest(audio.readframes(audio.getnframes())) != event["pcm_sha256"]:
                                raise ValueError("audio checksum mismatch")
                    with self.db:
                        self.db.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?)", (sid, event["event_id"],
                            event["producer_id"], event["sequence"], event["request_sha256"], json.dumps(event, ensure_ascii=False)))
                        if event["type"] == "end":
                            self.db.execute("UPDATE sessions SET ended=1,expected=? WHERE id=?", (event["sequence"], sid))
                except (ValueError, KeyError, OSError, wave.Error):
                    # Keep source bytes for recovery; do not claim a damaged archive is complete.
                    with self.db:
                        self.db.execute("UPDATE sessions SET failure='journal_or_audio_incomplete' WHERE id=?", (sid,))
        # Any live session from a previous process has an unconfirmed upstream end.
        for row in self.db.execute("SELECT id FROM sessions WHERE upstream_closed=0 AND failure IS NULL").fetchall():
            self.close_upstream(row[0], failure="server_restarted")
        for row in self.db.execute("SELECT id FROM sessions").fetchall():
            self.render(row[0])

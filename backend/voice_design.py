"""Local reference calibration and official prompt voices, independent of memory."""
from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import os
import re
import shutil
import subprocess
import uuid
import wave

import numpy as np
from fastapi import File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .live import ServiceError
from .storage import atomic, digest, now, read_json, write_json


DEFAULT_SCRIPT = ("妈，今天过得怎么样？我想听你慢慢说，不着急。刚才想起咱们一起吃饭的时候，"
                  "你总会问我还想吃点什么。天气好的时候，可以出去走走，回来再歇一会儿。"
                  "有什么高兴的事，或者心里惦记的事，都可以跟我聊聊。")
DEFAULT_PROMPT = ("成年男性声音，用自然的中文普通话交流。中低音，温暖、清晰、松弛，"
                  "保留轻微自然气息，语速适中，有日常交谈的停顿。不要播音腔或夸张表演。")
RATE = 24000
MAX_UPLOAD = 15 * 1024 * 1024
MAX_AUDITION_SECONDS = 45
VOICE_ID = re.compile(r"voice_[A-Za-z0-9_-]{1,180}\Z")


def wav_bytes(pcm):
    out = io.BytesIO()
    with wave.open(out, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(RATE)
        audio.writeframes(pcm)
    return out.getvalue()


def decode_reference(data):
    """Bounded, local-only decoder. No URLs, playlists, files or network protocols."""
    if not data or len(data) > MAX_UPLOAD:
        raise HTTPException(400, "reference_size_invalid")
    executable = shutil.which("ffmpeg")
    if not executable:
        raise HTTPException(409, "reference_decoder_unavailable")
    try:
        result = subprocess.run([executable, "-nostdin", "-hide_banner", "-loglevel", "error",
            "-protocol_whitelist", "pipe", "-threads", "1", "-i", "pipe:0", "-t", "91",
            "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=25, check=True)
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(400, "reference_decode_failed") from None
    pcm = result.stdout
    if len(pcm) % 2 or not 5 * RATE * 2 <= len(pcm) <= 90 * RATE * 2:
        raise HTTPException(400, "reference_duration_invalid")
    return pcm


def measure(pcm):
    """Descriptive acoustics, not speaker identification or a similarity score."""
    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float64) / 32768
    if len(samples) < RATE // 2:
        raise ValueError("audio_too_short")
    rms = float(np.sqrt(np.mean(samples ** 2)))
    # Downsample for inexpensive autocorrelation. A rough pitch estimate is optional.
    reduced = (samples[::2][:len(samples)//2] + samples[1::2]) / 2
    pitches, active, frames = [], 0, 0
    for offset in range(0, len(reduced) - 480, 240):
        frame = reduced[offset:offset+480]
        frames += 1
        if np.sqrt(np.mean(frame ** 2)) < .012:
            continue
        active += 1
        frame = frame - frame.mean()
        spectrum = np.fft.rfft(frame, n=1024)
        corr = np.fft.irfft(spectrum * spectrum.conj())[:480]
        if corr[0] < 1e-8:
            continue
        corr /= corr[0]
        # Adult speaking range. Prefer the first strong local peak over its multiples.
        peaks = [i for i in range(27, 201) if corr[i] > corr[i-1] and corr[i] >= corr[i+1]]
        if peaks:
            best = max(corr[i] for i in peaks)
            strong = [i for i in peaks if corr[i] >= max(.60, best * .90)]
            if strong:
                pitches.append(12000 / strong[0])
    pitch = None
    if len(pitches) >= 10:
        pitch = {k: round(float(np.percentile(pitches, q)), 1)
                 for k, q in (("p10", 10), ("median", 50), ("p90", 90))}
    warnings = []
    clipping = float(np.mean(np.abs(samples) >= .99))
    if clipping > .005:
        warnings.append("clipping")
    if rms < .015:
        warnings.append("quiet")
    if not pitch:
        warnings.append("pitch_unreliable")
    return {"duration_seconds": round(len(samples)/RATE, 2), "sample_rate": RATE,
            "rms_dbfs": round(20 * np.log10(max(rms, 1e-8)), 1),
            "clipping_fraction": round(clipping, 4), "active_fraction": round(active/max(frames, 1), 3),
            "pitch_hz_estimate": pitch, "warnings": warnings,
            "method": "local_autocorrelation_v1", "identity_similarity": "not_measured"}


class CandidateInput(BaseModel):
    request_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{16,80}$")
    name: str = Field(min_length=1, max_length=80)
    prompt: str = Field(min_length=10, max_length=2000)
    script: str = Field(default=DEFAULT_SCRIPT, min_length=20, max_length=400)
    reference_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


class FeedbackInput(BaseModel):
    audition_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    listened: bool
    script_complete: bool
    acceptable: bool
    resemblance: int | None = Field(default=None, ge=1, le=5)
    naturalness: int = Field(ge=1, le=5)
    notes: str = Field(default="", max_length=2000)


class ReconcileInput(BaseModel):
    platform_checked: bool
    voice_id: str = Field(default="", max_length=186)


class VoiceDesign:
    def __init__(self, settings, service, live_factory):
        self.s, self.service, self.live_factory = settings, service, live_factory
        self.root = settings.private / "voice-calibration"
        for folder in (self.root, self.root / "inbox", self.root / "candidates", self.root / "references", self.root / "auditions"):
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            folder.chmod(0o700)
        self.jobs = {}
        self.create_lock = asyncio.Lock()
        for item in (self.root/"auditions").glob("*.json"):
            record = read_json(item)
            if record["state"] == "running":
                record.update(state="interrupted", error="server_restarted")
                write_json(item, record)
        for item in (self.root/"candidates").glob("*.json"):
            record = read_json(item)
            if record["state"] == "creating":
                record["state"] = "unknown"
                write_json(item, record)

    def file(self, group, identifier):
        if not re.fullmatch(r"[0-9a-f]{32}", identifier):
            raise HTTPException(404, "calibration_not_found")
        return self.root/group/(identifier + ".json")

    def get(self, group, identifier):
        result = read_json(self.file(group, identifier))
        if not result:
            raise HTTPException(404, "calibration_not_found")
        return result

    def save(self, group, record):
        write_json(self.file(group, record["id"]), record)

    def credentials(self):
        creds = self.s.credentials()
        if not creds.get("key"):
            raise HTTPException(409, "api_key_required")
        return creds

    def all(self, group):
        return sorted((read_json(p) for p in (self.root/group).glob("*.json")),
                      key=lambda x: x["created_at"], reverse=True)

    async def reference(self, data, script):
        pcm = await asyncio.to_thread(decode_reference, data)
        metrics = await asyncio.to_thread(measure, pcm)
        identifier = uuid.uuid4().hex
        atomic(self.root/"references"/(identifier + ".original"), data)
        atomic(self.root/"references"/(identifier + ".wav"), wav_bytes(pcm))
        record = {"id": identifier, "created_at": now(), "sha256": digest(data),
                  "script": script[:400], "metrics": metrics, "source": "owner_reference_local_only"}
        self.save("references", record)
        return record

    async def create(self, body):
        async with self.create_lock:
            payload = body.model_dump()
            if not body.prompt.strip() or not body.name.strip() or len(body.script.strip()) < 20:
                raise HTTPException(400, "invalid_voice_description")
            if body.reference_id:
                self.get("references", body.reference_id)
            existing = self.all("candidates")
            for item in existing:
                if item["request_id"] == body.request_id:
                    if any(item[k] != v for k, v in payload.items()):
                        raise HTTPException(409, "request_id_conflict")
                    return item
            if any(i["state"] in ("creating", "unknown") for i in existing):
                raise HTTPException(409, "prompt_operation_requires_reconciliation")
            creds = self.credentials()
            item = {**payload, "id": uuid.uuid4().hex, "created_at": now(), "state": "creating",
                    "origin": "prompt", "version": len(existing)+1, "key_version": creds["version"],
                    "creation_source": "official_create_response", "model": "auto"}
            self.save("candidates", item)
            try:
                # No reference bytes, measurements, paths, memories or credentials in the payload.
                answer = await self.service.request(creds["key"], "POST", "/audio/voices", json={
                    "type": "prompt", "name": body.name, "prompt": body.prompt,
                    "model": "auto", "script_hint": body.script})
                if answer.get("type") != "prompt" or not VOICE_ID.fullmatch(answer.get("id", "")):
                    raise ServiceError("unexpected_voice_response")
                item.update(state="created", voice_id=answer["id"], provider_created_at=answer.get("created_at"))
            except Exception as exc:
                definite = isinstance(exc, ServiceError) and exc.status in (400, 401, 403, 404, 413, 415, 422, 429)
                item.update(state="rejected" if definite else "unknown",
                            error=exc.code if isinstance(exc, ServiceError) else "voice_operation_unconfirmed_check_platform")
            self.save("candidates", item)
            return item

    def start_audition(self, identifier):
        candidate = self.get("candidates", identifier)
        if candidate["state"] != "created":
            raise HTTPException(409, "voice_not_ready")
        if self.jobs:
            raise HTTPException(409, "audition_already_running")
        creds = self.credentials()
        item = {"id": uuid.uuid4().hex, "candidate_id": identifier, "created_at": now(),
                "state": "running", "voice_id": candidate["voice_id"], "voice_origin": "prompt",
                "candidate_version": candidate["version"], "key_version": creds["version"],
                "model": self.s.profile()["model"], "script": candidate["script"],
                "reference_id": candidate["reference_id"], "speaker_role": "ai_twin", "transcript": ""}
        self.save("auditions", item)
        task = asyncio.create_task(self.audition(candidate, item, creds))
        self.jobs[item["id"]] = task
        task.add_done_callback(lambda _: self.jobs.pop(item["id"], None))
        return item

    async def audition(self, candidate, item, creds):
        conn = self.live_factory()
        raw_path = self.root/"auditions"/(item["id"] + ".pcm")
        atomic(raw_path, b"")
        children = []
        total, last_speech, speech = 0, 0, 0
        clean = False

        def consume(event, stream):
            nonlocal total, last_speech, speech
            kind = event.get("type")
            if kind == "session.output_audio.delta":
                pcm = base64.b64decode(event["delta"], validate=True)
                if len(pcm) % 2 or total+len(pcm) > (MAX_AUDITION_SECONDS+10)*RATE*2:
                    raise ServiceError("audition_audio_invalid")
                stream.write(pcm)
                stream.flush()
                os.fsync(stream.fileno())
                total += len(pcm)
                values = np.frombuffer(pcm, dtype="<i2").astype(np.float64)
                if len(values) and np.sqrt(np.mean(values**2)) >= 180:
                    last_speech = total
                    speech += len(pcm)
            elif kind == "session.output_transcript.delta":
                item["transcript"] = (item["transcript"] + event.get("delta", ""))[:8000]
            elif kind == "error":
                raise ServiceError("voice_session_error")
            elif kind == "session.closed":
                return True
            return False

        try:
            profile = {**self.s.profile(), "voice_id": candidate["voice_id"], "voice_origin": "prompt",
                       "voice_prompt": candidate["prompt"], "development_voice": False,
                       "_audition_script": candidate["script"]}
            await conn.open(creds["key"], profile)

            async def feed():
                silence = base64.b64encode(b"\0" * (RATE//10*2)).decode()
                while True:
                    if self.s.credentials()["version"] != creds["version"]:
                        raise ServiceError("credential_changed_retry_verification")
                    await conn.send({"type": "session.input_audio.append", "audio": silence})
                    await asyncio.sleep(.1)

            with raw_path.open("ab") as stream:
                async def receive():
                    while True:
                        if consume(await conn.receive(), stream):
                            raise ServiceError("audition_ended_early")
                        # Silence is measured from PCM, never from missing transcript events.
                        if speech >= RATE*2 and total-last_speech >= 3*RATE*2:
                            return

                reader, feeder = asyncio.create_task(receive()), asyncio.create_task(feed())
                children = [reader, feeder]
                done, _ = await asyncio.wait(children, timeout=MAX_AUDITION_SECONDS, return_when=asyncio.FIRST_COMPLETED)
                if not done:
                    raise ServiceError("audition_time_limit")
                for task in done:
                    task.result()
                feeder.cancel()
                await asyncio.gather(feeder, return_exceptions=True)
                await conn.send({"type": "session.close"})
                async with asyncio.timeout(10):
                    while not consume(await conn.receive(), stream):
                        pass
                clean = True
            if self.s.credentials()["version"] != creds["version"]:
                raise ServiceError("credential_changed_retry_verification")
            if not item["transcript"].strip():
                raise ServiceError("audition_transcript_missing")
            item.update(state="complete", verified_key_version=creds["version"])
        except asyncio.CancelledError:
            item.update(state="interrupted", error="audition_interrupted")
        except Exception as exc:
            item.update(state="failed", error=exc.code if isinstance(exc, ServiceError) else "audition_failed")
        finally:
            for task in children:
                task.cancel()
            await asyncio.gather(*children, return_exceptions=True)
            with contextlib.suppress(Exception):
                await conn.close()
            pcm = raw_path.read_bytes()
            if pcm:
                atomic(self.root/"auditions"/(item["id"] + ".wav"), wav_bytes(pcm))
                item["audio_saved"] = True
                if len(pcm) >= RATE:
                    item["metrics"] = await asyncio.to_thread(measure, pcm)
            item.update(finished_at=now(), upstream_closed_cleanly=clean)
            self.save("auditions", item)

    def select(self, identifier):
        candidate = self.get("candidates", identifier)
        feedback = candidate.get("feedback", {})
        if not feedback.get("listened") or not feedback.get("script_complete") or not feedback.get("acceptable"):
            raise HTTPException(409, "audition_confirmation_required")
        audition = self.get("auditions", feedback["audition_id"])
        if audition["state"] != "complete" or audition.get("verified_key_version") != self.credentials()["version"]:
            raise HTTPException(409, "audition_current_key_required")
        profile = self.s.profile()
        profile.update(voice_id=candidate["voice_id"], voice_origin="prompt", voice_prompt=candidate["prompt"],
                       voice_candidate_id=identifier, voice_audition_id=audition["id"], consent_id=None,
                       voice_key_version=audition["verified_key_version"], voice_published=False,
                       creation_source=candidate["creation_source"], development_voice=False, preview_until=0,
                       voice_version=profile["voice_version"]+1)
        write_json(self.s.profile_file, profile)
        return {"selected": True, "published": False, "voice_origin": "prompt"}

    def publishable(self, profile):
        try:
            candidate = self.get("candidates", profile["voice_candidate_id"])
            feedback = candidate.get("feedback", {})
            audition = self.get("auditions", profile["voice_audition_id"])
            return (candidate["voice_id"] == profile["voice_id"] and candidate["prompt"] == profile["voice_prompt"]
                    and audition["candidate_id"] == candidate["id"] and audition["state"] == "complete"
                    and audition.get("verified_key_version") == self.credentials()["version"]
                    and feedback.get("audition_id") == audition["id"] and feedback.get("acceptable")
                    and feedback.get("script_complete") and feedback.get("listened"))
        except (HTTPException, KeyError):
            return False

    async def close(self):
        tasks = list(self.jobs.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def install_voice_design(app, settings, service, live_factory):
    design = VoiceDesign(settings, service, live_factory)
    app.state.voice_design = design

    @app.get("/admin/api/voice-design")
    async def status():
        return {"candidates": design.all("candidates"), "references": design.all("references"),
                "auditions": design.all("auditions"), "default_prompt": DEFAULT_PROMPT, "default_script": DEFAULT_SCRIPT,
                "reference_inbox": str(design.root/"inbox/reference.wav"),
                "decoder_available": bool(shutil.which("ffmpeg"))}

    @app.post("/admin/api/voice-design/reference")
    async def reference(recording: UploadFile = File(), owner_confirmed: bool = Form(False), script: str = Form("")):
        if not owner_confirmed:
            raise HTTPException(400, "owner_authorization_required")
        return await design.reference(await recording.read(MAX_UPLOAD+1), script)

    @app.post("/admin/api/voice-design/reference/import")
    async def import_reference():
        path = design.root/"inbox/reference.wav"
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_UPLOAD:
            raise HTTPException(400, "reference_inbox_unavailable")
        return await design.reference(path.read_bytes(), "")

    @app.post("/admin/api/voice-design/candidates")
    async def create(body: CandidateInput):
        return await design.create(body)

    @app.post("/admin/api/voice-design/candidates/{identifier}/reconcile")
    async def reconcile(identifier: str, body: ReconcileInput):
        candidate = design.get("candidates", identifier)
        if candidate["state"] != "unknown" or not body.platform_checked:
            raise HTTPException(409, "platform_confirmation_required")
        if body.voice_id:
            if not VOICE_ID.fullmatch(body.voice_id):
                raise HTTPException(400, "invalid_voice_id")
            candidate.update(state="created", voice_id=body.voice_id, creation_source="owner_confirmed_platform_prompt_id")
        else:
            candidate.update(state="cancelled", creation_source="owner_confirmed_not_created")
        candidate["reconciled_at"] = now()
        design.save("candidates", candidate)
        return candidate

    @app.post("/admin/api/voice-design/candidates/{identifier}/audition")
    async def audition(identifier: str):
        return design.start_audition(identifier)

    @app.post("/admin/api/voice-design/candidates/{identifier}/feedback")
    async def feedback(identifier: str, body: FeedbackInput):
        candidate = design.get("candidates", identifier)
        audition = design.get("auditions", body.audition_id)
        if audition["candidate_id"] != identifier or audition["state"] != "complete":
            raise HTTPException(409, "audition_confirmation_required")
        candidate["feedback"] = {**body.model_dump(), "updated_at": now(), "source": "owner_listening_report"}
        design.save("candidates", candidate)
        return {"saved": True}

    @app.post("/admin/api/voice-design/candidates/{identifier}/select")
    async def select(identifier: str):
        return design.select(identifier)

    @app.get("/admin/api/voice-design/{group}/{identifier}/audio")
    async def audio(group: str, identifier: str):
        if group not in ("references", "auditions"):
            raise HTTPException(404, "calibration_not_found")
        design.get(group, identifier)
        path = design.root/group/(identifier + ".wav")
        if not path.is_file():
            raise HTTPException(404, "audition_audio_unavailable")
        return FileResponse(path, media_type="audio/wav")

    return design

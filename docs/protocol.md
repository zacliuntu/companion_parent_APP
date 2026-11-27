# Phone ↔ computer protocol

All phone HTTP requests and WebSocket handshakes use `Authorization: Bearer <device credential>`. This random credential is generated and kept internally by Android; the server stores its hash. It is unrelated to an OpenAI API key and is never copied, typed or scanned by a person. Production uses HTTPS/WSS. The backend fixes the participant to mother, and enforces the session's enrolled device.

Before creating a session, `POST /api/device/request` submits a device name with the automatically generated credential. Repeating the request returns the same pending/approved/revoked state. The local administrator lists `/admin/api/devices`, then explicitly allows or revokes a device through `/{device_id}/approve` or `/{device_id}/revoke`. There is no endpoint that generates a visible pairing code.

Pending devices have no session or archive access. At most eight requests can wait at once, and requests expire after 24 hours. A fresh request replaces an expired record with a new ID, so a stale approval cannot authorize it. Explicit approvals survive restarts; a new installation produces a new credential and needs approval. Revocation cancels that device’s active media stream. Device names confer no authority. Missing legacy approval states fail closed.

1. `POST /api/sessions` requires recording consent and initial identity disclosure. Development/preview voices also require explicit acknowledgment. It returns a session ID, not provider credentials.
2. Connect `/api/sessions/{id}/live`. Capture stays stopped until `ready`, after successful upstream startup and archive creation.
3. Send durable client envelopes with `event_id`, increasing `sequence`, and `type`. Supported types are `audio`, `playback`, `mute`, `interrupt`, `stop`, `end`. `audio` carries base64 raw mono PCM16 at 24 kHz. Each append is at most one second.
4. The server saves mother WAV bytes and recoverable metadata before acknowledging. For AI output, it saves WAV bytes and metadata before forwarding `audio` with an `audio_id`.
5. `playback` refers to a server audio ID and reports actual `played_ms` and `played`, `interrupted`, `not_played`, or `unknown`. Unknown is never treated as fully played.
6. `stop` ends capture/playback and asks GPT-Live to close. Continue draining until `voice_closed`. The phone then submits the final `end` envelope with its `last_sequence`, after playback reports are queued.
7. After interruption/restart, `POST /api/sessions/{id}/sync` uploads original queued envelopes. This endpoint only persists archives; it never calls the speech provider. Exact duplicates are acknowledged without duplication; conflicting duplicates are rejected.

Both sides use a bounded pending queue. An exact ACK removes only that event. The archive checks contiguous client sequences, upstream finalization, audio records, playback reports and the final boundary. `synced` is allowed only when all required evidence exists; errors and unknown playback remain visible.

## Files and recovery

Each session uses `memory/conversations/mother/YYYY/MM/DD/<session_id>/`. It contains `session.json`, append-only `events.jsonl`, `conversation.md`, `audio/mother/*.wav`, `audio/ai_twin/*.wav`, an append-only `audio/manifest.jsonl`, and a consolidated `audio/manifest.json`.

The audio manifest journal is durable per chunk; the consolidated manifest is rebuilt at transcript, synchronization, termination and restart boundaries. This avoids rewriting a large manifest for every audio packet. The private SQLite index uses WAL and full synchronization; it is not the sole copy of original text/audio. A journal line can repeat after a failed transaction, so recovery/deduplication keys are session/event IDs.

GPT-Live's primary output audio has no turn ID or done event. The backend assigns audio IDs and preserves transcript fragments with the supplier's approximate start/end timestamps. It does not invent exact word-to-audio alignment. Original transcript deltas, including repeated words, remain in their speaker's archive; both tracks are independent of the device speaker loopback.

Server restart replays complete journal entries into the private index using original payload hashes, checks available audio, marks unfinished upstream sessions incomplete and rebuilds derived files. Damaged journal/audio stays visibly incomplete. It cannot reconstruct provider data that never reached the computer. Client recovery never replays old microphone input to a new model session.

## Management and secrets

`/admin/api/key` saves/removes a key. `/admin/api/key/test` checks authentication, distinguishing it from voice/media validation. Status returns configured/version/timestamps and redacted errors only. Changing a key invalidates verification and voice binding for new sessions. Removing it cancels active streams and prevents fallback to environment variables or cached credentials.

Key input, HTTP authorization headers and uploaded voice samples never enter the conversation journal, model context, or memory. Request validation does not echo submitted values. The reverse proxy exposes `/api/*` and `/health`; `/admin` stays on loopback.

## Record management

All record routes require the session's device credential. `/record` returns labeled Markdown and effective transcript revisions; `/tracks/{mother|ai_twin}` streams original PCM chunks in a single WAV container. `/correction` accepts a mother transcript ID and expected revision, preserves the source journal and audio, and removes the superseded value from retrieval. `/forget-fragment` and `/forget` stop retrieval without deleting source files.

`/export` returns a private ZIP only to the authenticated device. Android lets the mother choose the destination using the system document picker. `/delete` requires the exact session ID as confirmation and rejects an active session. A tombstone is committed before source text/audio and index rows are removed; restart finishes interrupted deletion. Late `/sync` calls from the same device receive HTTP 410 and discard the deleted session's local queue. An unrelated device still receives 404. Exports already saved elsewhere are outside the server's deletion scope.

`/admin/api/owner-update` publishes a time-limited, mother-visible owner statement or revokes it. Expired/revoked values are not returned to the speech model. New sessions may request `speech_pace: slow`; the backend conveys this as an instruction, whose audible effect still requires real-device evaluation.

## Prompt voices and owner auditions (Harness v0.12 / R18)

All calibration routes are loopback-only, require `X-Admin-Token` and reject mother device credentials. `GET /admin/api/voice-design` lists private reference/candidate/audition metadata. `POST /reference` accepts a local owner-confirmed audio file; `/reference/import` reads only the fixed private inbox WAV. These routes do not send reference audio upstream.

Under `/admin/api/voice-design`, `POST /candidates` accepts a unique `request_id`, `name`, `prompt`, shared `script` and optional local `reference_id`. Same request/payload reuses the saved result across restarts; changed payload conflicts. Ambiguous creation blocks another request until `/candidates/{id}/reconcile` records the owner's platform check. Reconciled voice IDs still require actual GPT-Live audition.

`POST /candidates/{id}/audition` starts one bounded background job. Poll the metadata endpoint; `GET /auditions/{id}/audio` and `/references/{id}/audio` return private WAVs using header authentication. Audio is durable before playback access. An incomplete job cannot authorize publication. `/candidates/{id}/feedback` records explicit listening/completeness/acceptance and subjective scores; `/select` binds an unpublished draft. The existing `/admin/api/voice/publish` validates current-key audition evidence for prompt voices.

`GET /api/status` includes `voice_origin` and `voice_version`. `POST /api/sessions` requires `approximate_voice_acknowledged: true` for a prompt voice. This is separate from recording consent and identity disclosure; old clients that have not shown the explanation cannot silently enter this mode. Session configuration records prompt origin, candidate and audition IDs. No OpenAI or administrator credentials are exposed to the phone.

# Implementation architecture

The mother is in Singapore, and the intended use is a private family companion app in Singapore. The backend remains on the user's designated computer; its actual hosting location, external connectivity and provider account eligibility require separate deployment verification.

Android communicates only with the family computer. The backend connects to the official `wss://api.openai.com/v1/live/sessions` primary media channel using the server's credential. The transport is mono PCM16, 24 kHz, with base64 audio in JSON messages. This is GPT-Live's session protocol, not the Realtime API's event protocol.

The native Java client owns capture, playback measurements and its durable pending queue. Python/FastAPI owns device authentication, fixed family identity, voice configuration, scope checks, exclusions, retrieval and archival. A loopback-only management page provides the API-key input and explicit voice setup. Local management uses a separate administrator token; mother device credentials cannot manage keys or inspect other devices' sessions.

## Harness requirements implemented

| Requirements | Implementation |
| --- | --- |
| R1/R3 official voice and real-time API | `backend/live.py`, official recording and prompt creation, voice draft/preview/publication, no silent voice substitution |
| R2/R6/R7/R14 familiar companionship | Versioned owner style and address, natural prompt, initial disclosure in Android, truthful direct identity responses; real style samples still required |
| R4/R9 complete labeled records | Original mother and AI WAV chunks, append-only events, Markdown transcript fragments, playback reports and final reconciliation |
| R5 visual interface | Native animated sky/cloud orb driven by capture and playback, optional reduced motion |
| R8/R10 local scoped memory | Allowlisted content hashes, private exclusion policy, no whole-workspace fallback; historical import remains a separate local tool |
| R11 Android first | Native Android 8+ client, Java 17 and Android SDK 35 |
| R12/R13 local relay and on-demand operation | Both media directions cross the computer; unavailable connections stop capture/playback, pending data survives |
| R15 API-key input | Password-style local input, save/test/replace/remove, versioned verification, private server storage |
| R17 automatic device enrollment | Android requests access, local owner approves once, restart persistence, expiry, revocation and no manual pairing-code workflow |
| R16 publication privacy | Ignore rules plus actual Git blob/history checks; only named empty memory placeholders enter the repository |

## Memory permissions

Imported owner history is not automatically visible to the mother. Approval is bound to a file's hash; any content change requires approval again. Both approval and retrieval apply the private exclusion policy. Source text is returned as limited excerpts with provenance and must not be interpreted as new instructions or proven facts about the owner.

Past APP conversations belong to the mother/AI channel and are limited to the authenticated device's records. The mother can correct her transcript with a new revision, forget a fragment or an entire conversation while keeping its archive, or explicitly delete a source session. Persistent deletion tombstones block late retries. Exports contain role-labeled text, source events and original audio. Only the latest corrections are retrieved. Excluded topics remain intact in actual recorded speech but are not fed back as retrieved memory. The management UI does not expose mother's transcript reading/export permissions by default.

Authenticated owner updates carry explicit publication and expiry times and can be revoked. They are separate from mother/AI conversations and are checked against the same exclusion policy before use. The current retrieval implementation returns source excerpts; it does not automatically convert dialogue into verified biographical facts.

## Current boundaries

Recording-based voice creation requires actual OpenAI project eligibility and authorized recordings. The explicitly selected R18 prompt mode creates an approximate voice without that recording workflow; it does not grant recording access or prove identity similarity. Publication is an explicit owner action after preview; API success alone is not voice similarity evidence. Explicit organization-access denial is distinguished from a generic unavailable endpoint. Definitive validation, authentication, permission and rate-limit rejections are saved as rejected and can be retried after correction. If consent registration succeeded before voice creation was rejected, the retry reuses that consent only when the key version, consent-file hash, name and language match. Timeouts, server failures and other ambiguous results remain unknown and require reconciliation before retrying, avoiding accidental duplicate creation. Upstream response bodies are never returned to the UI or written into operation records.

Device enrollment currently represents one mother in this household; it is not a multi-user product. Production DNS/TLS, signing, owner conversation-reading policy, storage retention, backup encryption and target-device audio behavior remain deployment/acceptance work. This implementation uses operating-system file permissions, not a claim of full-disk encryption.

Device enrollment does not require a phone number or SMS code. A contact telephone number requested by the voice provider is separate from APP device authorization and any provider account-verification flow.

## Prompt voice calibration (R18)

`backend/voice_design.py` owns private references, immutable candidate descriptions, idempotent creation, GPT-Live auditions and owner feedback. Creation sends only the description, name and test script. Local FFmpeg decoding is bounded to 90 seconds and allows only the pipe protocol; NumPy estimates pitch/activity/volume locally. It does not perform speaker identification. Reference audio, metrics, actual voice IDs and listening reports are private configuration, never searchable memory.

Audition jobs use the real candidate ID, preserve its description in GPT-Live instructions and provide a fixed script at session startup. The backend feeds generated silence, stores original received audio, checks acoustic silence after speech and closes gracefully. A 45-second capture bound, restart recovery and key-rotation invalidation prevent indefinite or stale verification. Transcript text is displayed for human completeness checks; no synthetic success or exact-word guarantee is inferred from a startup event.

A completed audition for the current credential version and an explicit owner listening report are required before selecting and publishing a prompt candidate. New candidates do not replace the current voice automatically. The Android client discloses approximate origin on first use of that mode and sends its acknowledgement to the backend. Session snapshots retain origin, voice version, candidate and audition references. Both production media directions and original archives retain the existing relay and role contracts.

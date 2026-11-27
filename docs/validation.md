# Validation · 2026-11-27 · v0.1.0

This is an installable development version. It is not a claim that all Harness acceptance scenarios passed on the mother's phone.

The user corrected the mother's location and intended project use to Singapore on 2026-11-27. Documentation now uses Singapore for current network and device acceptance. This correction does not relocate the backend, grant custom-voice access, or count as a new real-device test. The existing automatic device-enrollment flow does not use phone numbers or SMS codes.

| Check | Evidence / result |
| --- | --- |
| Python backend | 41 automated tests passed using temporary files, synthetic audio, fictional identities and a simulated GPT-Live service |
| Media/archives | Tests verify both directions, original PCM bytes, save-before-forward, explicit role labels, playback reconciliation, sequence gaps, conflicting duplicates, restart recovery and replay without another model request |
| Credentials/permissions | Tests verify write-only status, private file mode, rotation invalidating old results, no environment fallback after removal, separate administrator/device access and denied cross-device reads |
| Device enrollment (Harness v0.11 / R17) | Tests verify pending denial, explicit approval, repeated requests, 8-request limit, 24-hour expiry, stale approval rejection, restart persistence, same-name new-install denial, missing-state denial and active-stream termination on revocation |
| Memory | Explicit grants, content hashes, exclusions, missing-policy rejection, path/symlink rejection, prior conversation ownership, correction revisions, forgetting without deleting originals, scoped exports, deletion/restart tombstones and expiring owner updates are tested |
| Browser management | Headless Chrome checked local administrator login, initially blank masked key field, show/hide, desktop and 390px layouts, no horizontal overflow and no JavaScript exceptions; an isolated local server also verified automatic request display, allow/revoke actions and removal of pairing-code controls |
| Android APK | Native Android Debug APK compiled with Java 17, SDK 35, Gradle 8.10.2 and AGP 8.8.2; Android Lint passed with 0 errors and 6 warnings (localization, conservative free-space checks, and synchronous credential persistence) |
| Private original files | 1,578 existing local memory files checked against the pre-development SHA-256 baseline; none modified or removed |
| Publication checks | `.gitignore` and `tools/check_publish.py` block personal content; exact staged Git blobs and complete commit history are checked before sync |

## Real service checkpoint

On 2026-11-27, `/v1/models` returned HTTP 200 and listed the configured GPT-Live model. A primary GPT-Live connection returned `session.started` and was closed without microphone input. This was a separately identified built-in voice connection probe, not a published owner voice. Diagnostics retained privately contain no credential value.

## Not yet verified

- The owner saved the API key through the local form. Real authentication and a GPT-Live startup/close probe using a built-in development voice succeeded; no personal audio was sent. This does not validate audible responses, the media path from a real phone, or the owner’s voice.
- Official consent-phrase and voice-consent endpoints returned HTTP 404 with this project. The precise access cause, recording-voice eligibility, actual owner voice creation/binding, language/accent quality and owner/mother listening feedback remain unresolved. No owner recording was uploaded.
- No physical Android device or emulator audio loop was used. Microphone/audio routing, echo cancellation, long calls, real interruption latency and device-specific recovery still need tests on the target phone.
- The server runs on loopback only. DNS, external HTTPS access, the Singapore network path and provider regional eligibility have not been configured or accepted.
- The first version offers complete source archives, scoped retrieval and disabling retrieval of prior conversations. Correction, export, deletion and expiring owner updates are implemented and tested. Structured automatic long-term fact extraction and configurable administrator reading permissions remain further Harness work. Reading the mother's conversations is not automatically granted to the administrator.
- Formal signing, release distribution, retention/backup policy and disk encryption remain deployment work.

The tests deliberately keep simulated provider behavior distinct from official API success. Public CI does not require or receive a personal API key or memory data.

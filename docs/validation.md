# Validation · 2026-11-27 · v0.1.0

This is an installable development version. It is not a claim that all Harness acceptance scenarios passed on the mother's phone.

The user corrected the mother's location and intended project use to Singapore on 2026-11-27. Documentation now uses Singapore for current network and device acceptance. This correction does not relocate the backend, grant custom-voice access, or count as a new real-device test. The existing automatic device-enrollment flow does not use phone numbers or SMS codes.

| Check | Evidence / result |
| --- | --- |
| Python backend | 66 automated tests passed using temporary files, synthetic audio, fictional identities and a simulated GPT-Live service |
| Voice creation failures | Tests distinguish explicit organization denial from generic 404, keep upstream bodies private, allow retries after definite rejection, reuse a successful consent, reject reuse after key/recording changes, and retain the reconciliation gate for ambiguous results; management JavaScript syntax checked |
| Media/archives | Tests verify both directions, original PCM bytes, save-before-forward, explicit role labels, playback reconciliation, sequence gaps, conflicting duplicates, restart recovery and replay without another model request |
| Credentials/permissions | Tests verify write-only status, private file mode, rotation invalidating old results, no environment fallback after removal, separate administrator/device access and denied cross-device reads |
| Device enrollment (Harness v0.11 / R17) | Tests verify pending denial, explicit approval, repeated requests, 8-request limit, 24-hour expiry, stale approval rejection, restart persistence, same-name new-install denial, missing-state denial and active-stream termination on revocation |
| Memory | Explicit grants, content hashes, exclusions, missing-policy rejection, path/symlink rejection, prior conversation ownership, correction revisions, forgetting without deleting originals, scoped exports, deletion/restart tombstones and expiring owner updates are tested |
| Browser management (earlier baseline) | Earlier development checks recorded that headless Chrome checked local administrator login, initially blank masked key field, show/hide, desktop and 390px layouts, no horizontal overflow and no JavaScript exceptions; an isolated local server also verified automatic request display, allow/revoke actions and removal of pairing-code controls |
| Android APK | Native Android Debug APK compiled with Java 17, SDK 35, Gradle 8.10.2 and AGP 8.8.2; Android Lint passed with 0 errors and 6 warnings (localization, conservative free-space checks, and synchronous credential persistence) |
| Private original files (earlier baseline) | 1,578 existing local memory files checked against the pre-development SHA-256 baseline; none modified or removed |
| Publication checks | `.gitignore` and `tools/check_publish.py` block personal content; exact staged Git blobs and complete commit history are checked before sync |

## Real service checkpoint

On 2026-11-27, `/v1/models` returned HTTP 200 and listed the configured GPT-Live model. A primary GPT-Live connection returned `session.started` and was closed without microphone input. This was a separately identified built-in voice connection probe, not a published owner voice. Diagnostics retained privately contain no credential value.

A later validation-only `POST /v1/audio/voice_consents`, with the required recording omitted, returned HTTP 404 and explicitly stated that the organization does not have access to the endpoint. No recording was uploaded or consent/voice created. This narrows the observed blocker to organization endpoint access; the grant criteria and account configuration still require provider confirmation. Read endpoints continue to return a generic 404. This result is distinct from an app-side route error or proof that the API key itself is invalid.

## Prompt voice checkpoint · Harness v0.12 / R18

The saved project key successfully created a prompt voice through the official API and generated approximately 25.74 seconds of original GPT-Live audition audio with a clean session close. A second candidate, designed using coarse local reference-pitch observations, produced approximately 28.32 seconds of audio and a spoken transcript. These are real API results, not mock responses or validation-only requests. The original PCM/WAV and provider IDs remain private.

A user-selected existing recording was read locally and a 55-second excerpt imported for comparison. Its original-file hash and extraction offsets are recorded privately; the original file was not edited. No reference audio, reference transcript, memory or biometric embedding was sent to the provider. The reference is read speech, so it does not establish conversational style or identity similarity. Neither candidate was automatically selected or published; owner and mother listening assessments are still pending.

The updated APK and Android Lint completed successfully with 0 errors and 6 existing warnings. Both management JavaScript files passed syntax checks; HTML IDs and script selectors were cross-checked. The updated local service returned HTTP 200 for authenticated calibration metadata and original WAVs, and HTTP 401 without management credentials. Deployment preserved all 1,576 currently present memory files, the saved credential file and the original reference file byte-for-byte.

Thirteen additional tests cover creation idempotence across restart, rejection/unknown outcomes, local-only reference analysis and file permissions, real-audio-shaped audition persistence, owner feedback gates, key rotation, phone disclosure acknowledgement, origin snapshots and interrupted jobs. All provider behavior in these automated tests is simulated; the real calls above are separate.

## Not yet verified

- The owner saved the API key through the local form. Real authentication and a GPT-Live startup/close probe using a built-in development voice succeeded; no personal audio was sent. The later R18 checkpoint below validates audible prompt-voice output; this still does not validate the media path from a real phone or the owner’s perceived voice likeness.
- The current organization is explicitly denied access to the voice-consent creation endpoint. Access has not been enabled, and actual owner voice creation/binding, language/accent quality and owner/mother listening feedback remain unverified. No owner recording was uploaded. The new calibration UI has not received a browser visual or interaction check because browser control timed out again; static JavaScript and local authenticated HTTP checks are recorded separately.
- No physical Android device or emulator audio loop was used. Microphone/audio routing, echo cancellation, long calls, real interruption latency and device-specific recovery still need tests on the target phone.
- The server runs on loopback only. DNS, external HTTPS access, the Singapore network path and provider regional eligibility have not been configured or accepted.
- The first version offers complete source archives, scoped retrieval and disabling retrieval of prior conversations. Correction, export, deletion and expiring owner updates are implemented and tested. Structured automatic long-term fact extraction and configurable administrator reading permissions remain further Harness work. Reading the mother's conversations is not automatically granted to the administrator.
- Formal signing, release distribution, retention/backup policy and disk encryption remain deployment work.

The tests deliberately keep simulated provider behavior distinct from official API success. Public CI does not require or receive a personal API key or memory data.

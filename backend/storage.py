from __future__ import annotations

import hashlib
import json
import os
import secrets
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise ValueError("Refusing symlink storage")
    fd, name = tempfile.mkstemp(prefix=".write-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def write_json(path: Path, value) -> None:
    atomic(path, json.dumps(value, ensure_ascii=False, indent=2).encode())


def read_json(path: Path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


class Settings:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.private = self.root / ".local"
        self.private.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.private.chmod(0o700)
        self.memory = self.root / "memory"
        self.memory.mkdir(exist_ok=True, mode=0o700)
        self.admin_file = self.private / "admin-token"
        if not self.admin_file.exists():
            atomic(self.admin_file, secrets.token_urlsafe(32).encode())
        self.admin_token = self.admin_file.read_text()
        self.credentials_file = self.private / "credentials.json"
        self.profile_file = self.private / "profile.json"
        self.devices_file = self.private / "devices.json"
        self.approvals_file = self.private / "memory-approvals.json"
        identity_file = self.private / "identity.json"
        if not identity_file.exists():
            write_json(identity_file, {key: secrets.token_hex(16) for key in
                       ("account_id", "owner_id", "twin_id", "participant_id", "relationship_id")})
        self.identity = read_json(identity_file)
        local_policy = self.private / "memory-exclusions.json"
        harness_policy = self.root.parent / "Digital_Twin_APP_Harness/references/memory-exclusions.json"
        self.policy = local_policy if local_policy.exists() else harness_policy

    def credentials(self):
        return read_json(self.credentials_file, {"version": 0})

    def credential_status(self):
        value = self.credentials()
        return {"configured": bool(value.get("key")), "version": value["version"],
                "updated_at": value.get("updated_at"), "verification": value.get("verification", {})}

    def save_key(self, key: str):
        key = key.strip()
        if not key or len(key) > 1024 or any(c.isspace() for c in key):
            raise ValueError("请输入有效的 API 密钥")
        value = {"key": key, "version": self.credentials()["version"] + 1, "updated_at": now()}
        write_json(self.credentials_file, value)
        return self.credential_status()

    def remove_key(self):
        write_json(self.credentials_file, {"version": self.credentials()["version"] + 1, "updated_at": now()})

    def record_verification(self, version, result):
        current = self.credentials()
        if current["version"] != version:
            return False
        current["verification"] = result
        write_json(self.credentials_file, current)
        return True

    def profile(self):
        return read_json(self.profile_file, {"owner_name": "儿子", "address": "妈", "style": "",
            "voice_id": "", "voice_published": False, "voice_key_version": None,
            "model": "gpt-live-1.1", "development_voice": False,
            "persona_version": 1, "voice_version": 0})

    def device(self, token: str):
        if not token or len(token) > 256:
            return None
        found = read_json(self.devices_file, {}).get(digest(token.encode()))
        return found if found and found.get("state") == "approved" else None

    def enroll(self, token: str, label: str):
        if not 32 <= len(token) <= 256 or any(c.isspace() for c in token):
            raise ValueError("invalid_device_request")
        devices = read_json(self.devices_file, {})
        # Pending requests expire and cannot crowd the owner's approval view forever.
        cutoff = (datetime.now(timezone.utc)-timedelta(hours=24)).isoformat()
        devices = {k: v for k, v in devices.items() if v.get("state") != "pending" or v["created_at"] > cutoff}
        key = digest(token.encode())
        if key in devices:
            if "state" not in devices[key]:
                devices[key]["state"] = "pending"
                write_json(self.devices_file, devices)
            return devices[key]
        if len(devices) >= 128 or sum(v.get("state") == "pending" for v in devices.values()) >= 8:
            raise ValueError("device_request_queue_full")
        device = {"id": secrets.token_hex(16), "participant_id": self.identity["participant_id"],
                  "created_at": now(), "label": label, "state": "pending"}
        devices[key] = device
        write_json(self.devices_file, devices)
        return device

    def devices(self):
        cutoff = (datetime.now(timezone.utc)-timedelta(hours=24)).isoformat()
        return [{**v, "state": "expired" if v.get("state", "pending") == "pending" and v["created_at"] <= cutoff else v.get("state", "pending"),
                 "label": v.get("label", "Android 手机")} for v in read_json(self.devices_file, {}).values()]

    def decide_device(self, device_id, approve):
        devices = read_json(self.devices_file, {})
        found = next((v for v in devices.values() if v["id"] == device_id), None)
        if not found:
            raise ValueError("device_not_found")
        if approve and found.get("state", "pending") == "pending" and found["created_at"] <= (datetime.now(timezone.utc)-timedelta(hours=24)).isoformat():
            raise ValueError("device_request_expired")
        found["state"] = "approved" if approve else "revoked"
        found["decided_at"] = now()
        write_json(self.devices_file, devices)
        return found

    def owner_update(self):
        value = read_json(self.memory/"approved/owner-updates.json", {})
        current = value.get("current")
        if not current or current.get("revoked") or datetime.fromisoformat(current["expires_at"]) <= datetime.now(timezone.utc):
            return None
        return current

    def publish_update(self, text, hours):
        path = self.memory/"approved/owner-updates.json"
        data = read_json(path, {"version": 0, "history": []})
        if data.get("current"):
            data["history"].append(data["current"])
        data["version"] += 1
        data["current"] = {"version": data["version"], "text": text, "source": "owner_authenticated_input",
            "owner_id": self.identity["owner_id"], "scope": "owner_recent_update", "visibility": "mother",
            "published_at": now(), "expires_at": (datetime.now(timezone.utc)+timedelta(hours=hours)).isoformat(),
            "revoked": not bool(text)}
        write_json(path, data)
        return data["current"]

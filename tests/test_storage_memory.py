import json
import stat

import pytest

from backend.memory import MemoryService, MemoryDenied
from backend.storage import read_json, write_json


def test_credentials_write_only_restart_and_rotation(settings):
    status = settings.save_key("synthetic-test-credential")
    assert status["configured"] and "synthetic" not in json.dumps(status)
    assert stat.S_IMODE(settings.credentials_file.stat().st_mode) == 0o600
    settings.record_verification(status["version"], {"authentication": "passed"})
    new = settings.save_key("replacement-test-credential")
    assert not settings.record_verification(status["version"], {"authentication": "passed"})
    assert not new["verification"]
    settings.remove_key()
    assert not settings.credential_status()["configured"]
    assert "synthetic" not in settings.credentials_file.read_text()


def test_empty_key_preserves_prior(settings):
    settings.save_key("synthetic-test-credential")
    with pytest.raises(ValueError):
        settings.save_key("   ")
    assert settings.credentials()["key"] == "synthetic-test-credential"


def test_device_token_stored_as_hash(settings):
    token = 'synthetic-device-credential-for-testing-only'
    device = settings.enroll(token, 'Test Android')
    assert settings.device(token) is None
    approved = settings.decide_device(device['id'], True)
    assert settings.device(token) == approved
    assert approved['id'] == device['id'] and approved['state'] == 'approved'
    assert settings.device("unknown") is None
    assert token not in settings.devices_file.read_text()


def put(settings, relative, text):
    path = settings.memory / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_memory_is_opt_in_content_bound_and_revocable(settings):
    memory = MemoryService(settings)
    path = put(settings, "history/codex/family.md", "妈妈喜欢春天一起看花。")
    assert not memory.search("一起看花")
    memory.approve("history/codex/family.md")
    assert memory.search("一起看花")[0]["text"] == "妈妈喜欢春天一起看花。"
    path.write_text("妈妈喜欢一起看花，但是原文件已修改。")
    assert not memory.search("一起看花")
    memory.approve("history/codex/family.md")
    memory.revoke("history/codex/family.md")
    assert not memory.search("一起看花")


@pytest.mark.parametrize("relative,text", [("history/codex/denied-id.md", "家庭内容"),
    ("history/codex/work.md", "ExcludedCorp 工作资料"), ("history/codex/other.md", "internal return"),
    ("history/codex/id.md", "project: blocked-project")])
def test_all_exclusion_paths(settings, relative, text):
    put(settings, relative, text)
    with pytest.raises(MemoryDenied):
        MemoryService(settings).approve(relative)


def test_memory_fails_closed_and_never_follows_external_paths(settings, tmp_path):
    memory = MemoryService(settings)
    with pytest.raises(MemoryDenied):
        memory.approve("../private.md")
    outside = tmp_path / "outside.md";outside.write_text("private")
    link = settings.memory / "approved/link.md";link.parent.mkdir();link.symlink_to(outside)
    with pytest.raises(MemoryDenied):
        memory.approve("approved/link.md")
    settings.policy.unlink()
    with pytest.raises(MemoryDenied):
        memory.search("家庭")

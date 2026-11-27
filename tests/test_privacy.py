import importlib.util
from pathlib import Path


spec = importlib.util.spec_from_file_location('publish_check', Path(__file__).resolve().parents[1]/'tools/check_publish.py')
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def test_only_named_empty_memory_directories_are_publishable():
    assert check.inspect('memory/history/codex/.gitkeep', b'') is None
    assert check.inspect('memory/history/codex/private.md', b'private')
    assert check.inspect('memory/history/codex/.gitkeep', b'private')
    assert check.inspect('memory/private-session-name/.gitkeep', b'')


def test_credentials_private_files_and_audio_are_blocked():
    for path in ['.local/credentials.json','.env.local','android/local.properties','sample.wav','.memory-import-state/snapshot.json']:
        assert check.inspect(path,b'example')
    assert check.inspect('backend/accidental.py', ('sk-'+'X'*50).encode())
    assert check.inspect('backend/example.py', b'key = read_from_private_store()') is None

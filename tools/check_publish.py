#!/usr/bin/env python3
"""Inspect exact Git blobs, not just ignore rules. Prints paths, never secret values."""
import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMPTY = {"memory/.gitkeep", "memory/history/codex/.gitkeep", "memory/history/chatgpt/.gitkeep",
         "memory/conversations/mother/.gitkeep", "memory/approved/.gitkeep"}
BLOCKED_PARTS = {".local", ".memory-import-state", ".venv", "参考", "voice-recordings", "__pycache__", "artifacts", ".gradle", "build"}
PATTERNS = [re.compile(rb"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}"),
            re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
            re.compile(rb"\bgh[pousr]_[A-Za-z0-9_]{25,}"),
            re.compile(rb"\bgithub_pat_[A-Za-z0-9_]{30,}")]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def inspect(path, data):
    parts = set(Path(path).parts)
    name = Path(path).name
    if path.startswith('memory/'):
        return None if path in EMPTY and data == b'' else "private memory path"
    if parts & BLOCKED_PARTS or path.startswith('tools/memory_import/'):
        return "private runtime/import path"
    if name.startswith('.env') and name != '.env.example':
        return "environment file"
    if path.lower().endswith(('.pem','.key','.keystore','.jks','.wav','.pcm','.mp3','.m4a','.webm','.db','.sqlite','.sqlite3','.apk','.aab','.zip')) or re.search(r'\.(db|sqlite3?)-(wal|shm)$', path):
        return "private or generated binary"
    if path.endswith('local.properties') or name in ('credentials.json','admin-token','memory-exclusions.json','devices.json'):
        return "local configuration"
    if any(p.search(data) for p in PATTERNS):
        return "credential-shaped value"
    return None


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--staged',action='store_true');parser.add_argument('--history',action='store_true')
    args=parser.parse_args();blobs=[]
    if args.history:
        for commit in git('rev-list','HEAD').decode().splitlines():
            for entry in git('ls-tree','-r','-z',commit).split(b'\0'):
                if not entry:continue
                meta,path=entry.split(b'\t',1);mode,kind,sha=meta.split()
                if kind in (b'blob', b'commit'):blobs.append((path.decode(),sha.decode(),mode.decode()))
    else:
        for entry in git('ls-files','-s','-z').split(b'\0'):
            if not entry:continue
            meta,path=entry.split(b'\t',1);mode,sha,stage=meta.split()
            blobs.append((path.decode(),sha.decode(),mode.decode()))
    errors=[];seen=set()
    for path,sha,mode in blobs:
        if (path,sha) in seen:continue
        seen.add((path,sha))
        reason="symlink or submodule" if mode not in ('100644','100755') else inspect(path,git('cat-file','blob',sha))
        if reason:errors.append((path,reason))
    if errors:
        for path,reason in errors:print(f'BLOCKED: {path} ({reason})')
        return 1
    print(f'Privacy check passed: {len(seen)} Git file versions inspected; no memory content or credential patterns.')
    return 0


if __name__=='__main__':sys.exit(main())

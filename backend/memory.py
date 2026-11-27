from __future__ import annotations

import json
import re
from pathlib import Path

from .storage import Settings, digest, read_json, write_json


class MemoryDenied(ValueError):
    pass


class MemoryService:
    """Explicit, content-hash bound grants. Never search arbitrary workspace files."""
    def __init__(self, settings: Settings):
        self.s = settings

    def policy(self):
        try:
            value = json.loads(self.s.policy.read_text())
            for key in ("excluded_project_ids", "denied_conversation_ids", "direct_patterns", "context_groups"):
                if not isinstance(value[key], list):
                    raise ValueError(key)
            return value
        except (OSError, ValueError, KeyError, TypeError):
            raise MemoryDenied("排除规则不可用，记忆检索已停止") from None

    def load(self, relative: str):
        p = self.s.memory / relative
        if p.is_symlink() or not p.resolve().is_relative_to(self.s.memory.resolve()) or p.suffix != ".md":
            raise MemoryDenied("无效记忆路径")
        if any(part.startswith('.') for part in Path(relative).parts):
            raise MemoryDenied("无效记忆路径")
        if not (relative.startswith("history/") or relative.startswith("approved/")):
            raise MemoryDenied("只能授权本人历史或明确整理的资料")
        if p.stat().st_size > 2_000_000:
            raise MemoryDenied("请先将大文件整理为必要片段")
        data = p.read_bytes()
        text = data.decode()
        policy = self.policy()
        if p.stem in policy["denied_conversation_ids"]:
            raise MemoryDenied("该来源已排除")
        if any(str(x) in text for x in policy["excluded_project_ids"]):
            raise MemoryDenied("该项目已排除")
        try:
            if any(re.search(x, relative + '\n' + text, re.I) for x in policy["direct_patterns"]):
                raise MemoryDenied("该资料已排除")
            if any(all(re.search(x, text, re.I) for x in group) for group in policy["context_groups"]):
                raise MemoryDenied("该上下文已排除")
        except re.error:
            raise MemoryDenied("排除规则无效") from None
        return data, text

    def approve(self, relative: str):
        data, _ = self.load(relative)
        approvals = read_json(self.s.approvals_file, {})
        approvals[relative] = {"sha256": digest(data), "visibility": "mother"}
        write_json(self.s.approvals_file, approvals)

    def safe_snippets(self, snippets):
        """Keep actual speech in archives; do not feed excluded topics back as memory."""
        policy = self.policy()
        try:
            return [s for s in snippets if not any(re.search(p, s["text"], re.I) for p in policy["direct_patterns"])
                    and not any(all(re.search(p, s["text"], re.I) for p in group) for group in policy["context_groups"])]
        except re.error:
            raise MemoryDenied("排除规则无效") from None

    def revoke(self, relative: str):
        approvals = read_json(self.s.approvals_file, {})
        approvals.pop(relative, None)
        write_json(self.s.approvals_file, approvals)

    def search(self, query: str, limit=4):
        self.policy()  # fail closed even if nothing has been approved
        query = query.strip()[:500]
        terms = set(re.findall(r"[a-z0-9]{2,}", query.lower()))
        chinese = ''.join(re.findall(r"[\u4e00-\u9fff]+", query))
        terms.update(chinese[i:i+2] for i in range(len(chinese)-1))
        if not terms:
            return []
        results = []
        for relative, grant in read_json(self.s.approvals_file, {}).items():
            try:
                data, text = self.load(relative)
            except (OSError, UnicodeError, MemoryDenied):
                continue
            if grant.get("visibility") != "mother" or digest(data) != grant.get("sha256"):
                continue
            for passage in re.split(r"\n\s*\n", text):
                score = sum(term in passage.lower() for term in terms)
                if score:
                    results.append({"source": relative, "text": passage[:1100], "score": score,
                                    "provenance": "本人授权资料；引用和 AI 建议并非已核实经历"})
        return sorted(results, key=lambda x: x["score"], reverse=True)[:limit]

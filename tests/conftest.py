import json

import pytest

from backend.storage import Settings


@pytest.fixture
def settings(tmp_path):
    s = Settings(tmp_path)
    s.policy = s.private / "memory-exclusions.json"
    s.policy.write_text(json.dumps({"excluded_project_ids": ["blocked-project"],
        "denied_conversation_ids": ["denied-id"], "direct_patterns": ["ExcludedCorp"],
        "context_groups": [["return", "internal"]]}))
    return s

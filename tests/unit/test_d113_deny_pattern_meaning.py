"""D113 (D112 decision 6): the meaning of a deny pattern, written into the policy
document (WP-09 section 2.3) without changing it.

These tests pin what the matcher (``agent_core.safety.paths.matches``) already
does, so that the document and the code cannot drift apart:

1. ``dir/**`` denies everything under ``dir/``, not ``dir`` itself.
2. An exact path denies that path only, not the files under it.
3. A ``.`` segment is not normalized: matching is on the text. A resource path
   with a ``.`` segment never reaches the matcher, because the file broker
   refuses it (PATH_INVALID).
"""

from __future__ import annotations

import pytest

from agent_core.adapters.file_broker import split_target
from agent_core.safety.paths import matches
from agent_core.types.errors import FileOperationFailedError
from agent_core.types.files import FileEffect
from agent_core.types.ledger import DenyResource
from support import builders as b
from support import safety_world as sw


def test_a_directory_pattern_does_not_match_the_directory_itself() -> None:
    assert matches("workspace/secret/**", "workspace/secret/a.txt")
    assert matches("workspace/secret/**", "workspace/secret/sub/a.txt")
    assert not matches("workspace/secret/**", "workspace/secret")
    assert not matches("workspace/secret/**", "workspace/secretx/a.txt")


def test_an_exact_path_does_not_deny_the_files_under_it() -> None:
    assert matches("workspace/secret", "workspace/secret")
    assert not matches("workspace/secret", "workspace/secret/a.txt")


def test_a_dot_segment_is_matched_as_text_and_not_normalized() -> None:
    assert matches("workspace/**", "workspace/./a.txt")
    assert not matches("workspace/a.txt", "workspace/./a.txt")
    assert not matches("workspace/**", "./workspace/a.txt")
    assert not matches("./workspace/**", "workspace/a.txt")
    assert matches("workspace/./a.txt", "workspace/./a.txt")


def test_a_pattern_with_a_dot_segment_is_accepted_and_names_only_that_text() -> None:
    sw.policy(deny_resources=("workspace/./a.txt",))
    DenyResource(op="deny_resource", tenant_id=b.TENANT, path="workspace/./a.txt")


@pytest.mark.parametrize("path", ["workspace/./a.txt", "./workspace/a.txt", "workspace/."])
def test_a_resource_path_with_a_dot_segment_is_refused_by_the_file_broker(path: str) -> None:
    with pytest.raises(FileOperationFailedError) as caught:
        split_target(path)
    assert "PATH_INVALID" in str(caught.value)
    assert caught.value.effect is FileEffect.NONE

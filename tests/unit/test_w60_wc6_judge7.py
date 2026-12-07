"""W60 (W-C6, seventh round): the designer's decisions on the W59 points,
red first on the W59 judge (55eab20).

- Decision 1: the authority's store and the anchor key have no set-user-ID,
  set-group-ID or sticky bit either (``mode & 0o7000 == 0``); one set is a
  FAIL (W59 left them unjudged: the store 1700 and 2700 PASSED).
- Decision 2 (item 14, PF-06): ``image_id: null`` says the work image is
  absent, which is UNCONFIRMED (item 14 does not pull it, W51 item 14). No
  ``image_id`` field, or an ID that is not ``sha256:`` and 64 lowercase hex
  digits, is a malformed fact and a FAIL.
- Decisions 3 to 5 change no code: a mismatched approval stays a
  ``BoundsError`` (I1), the order of the named reasons stays, and B's
  capability discovery gives ``image_id`` when (1) takes the judge in.

The facts are the decided layout of ``support.e6_spec_fixture``. Every
value is synthetic.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from support import e6_evidence as e6
from support import e6_spec_fixture as fx

SPECIAL = "the {what} has a set-user-ID, set-group-ID or sticky bit"
IMAGE_ABSENT = "no work image: item 14 does not pull it, the temporary container did not run"
IMAGE_NOT_SHOWN = "the image of the temporary container is not shown"
IMAGE_MALFORMED = "the image ID of the temporary container is malformed"
OTHER_IMAGE = "sha256:" + "7" * 64
_DROP = object()


def _approval() -> Any:
    return e6.preflight_expected(fx.expected_doc())


def _judge(items: dict[str, Any], *, approval: Any = _DROP) -> dict[str, Any]:
    expected = _approval() if approval is _DROP else approval
    verdicts: dict[str, Any] = e6.judge_preflight(items, expected, ledger=fx.good_ledger())
    return verdicts


def _stores(what: str, mode: str) -> Any:
    items = fx.good_items()
    items["PF-07"]["protected_stores"][what]["mode"] = mode
    return _judge(items)["PF-07"]


def _pf06(**change: Any) -> dict[str, Any]:
    items = fx.good_items()
    pf06 = copy.deepcopy(items["PF-06"])
    pf06.update(change)
    items["PF-06"] = {k: v for k, v in pf06.items() if v is not _DROP}
    return items


def _verdict(verdict: Any, result: str, reason: str) -> None:
    assert (verdict.result, verdict.reasons) == (result, (reason,)), verdict


def test_the_decided_layout_passes_pf06_and_pf07() -> None:
    verdicts = _judge(fx.good_items())
    assert verdicts["PF-06"].result == e6.PASS, verdicts["PF-06"]
    assert verdicts["PF-07"].result == e6.PASS, verdicts["PF-07"]


# ---------------------------------------------------------------- decision 1


@pytest.mark.parametrize(
    ("what", "mode"),
    [
        ("authority_store", "1700"),  # sticky
        ("authority_store", "2700"),  # set-group-ID
        ("authority_store", "4700"),  # set-user-ID
        ("authority_store", "7700"),
        ("anchor_key", "4400"),
        ("anchor_key", "2400"),
        ("anchor_key", "1400"),
        ("anchor_key", "6600"),
    ],
)
def test_decision1_a_special_bit_fails(what: str, mode: str) -> None:
    """W59 judgment 1: the special bits were not judged (1700 and 2700
    PASSED); now any one of them is a FAIL."""
    _verdict(_stores(what, mode), e6.FAIL, SPECIAL.format(what=what))


@pytest.mark.parametrize(("what", "mode"), [("authority_store", "0700"), ("anchor_key", "0400")])
def test_decision1_the_decided_modes_pass(what: str, mode: str) -> None:
    assert _stores(what, mode).result == e6.PASS


def test_decision1_a_group_or_other_bit_is_named_before_a_special_bit() -> None:
    """The reasons of W59 keep their place: a mode that also lets a role in
    or gives its group a bit is named as before."""
    _verdict(
        _stores("authority_store", "1770"),
        e6.FAIL,
        "the authority_store gives its group or others a permission",
    )


def test_decision1_a_special_bit_is_named_before_the_owner_bits() -> None:
    _verdict(_stores("anchor_key", "4000"), e6.FAIL, SPECIAL.format(what="anchor_key"))


def test_decision1_a_special_bit_outranks_an_unknown_acl() -> None:
    items = fx.good_items()
    items["PF-07"]["protected_stores"]["anchor_key"]["mode"] = "2400"
    items["PF-07"]["protected_stores"]["authority_store"]["extended_acl"] = True
    _verdict(_judge(items)["PF-07"], e6.FAIL, SPECIAL.format(what="anchor_key"))


# ---------------------------------------------------------------- decision 2


def test_decision2_a_null_image_is_unconfirmed() -> None:
    """W59 judgment 2: ``image_id: null`` (the image is absent) was a FAIL;
    it is UNCONFIRMED (W51 item 14: the image is not pulled)."""
    _verdict(_judge(_pf06(image_id=None))["PF-06"], e6.UNCONFIRMED, IMAGE_ABSENT)


def test_decision2_a_null_image_is_unconfirmed_without_an_approval() -> None:
    _verdict(_judge(_pf06(image_id=None), approval=None)["PF-06"], e6.UNCONFIRMED, IMAGE_ABSENT)


def test_decision2_a_null_image_is_unconfirmed_without_the_placement() -> None:
    """No image, no temporary container: its placement cannot be shown."""
    items = _pf06(image_id=None, container_cgroup_under_parent=_DROP, parent_owner_uid=_DROP)
    _verdict(_judge(items)["PF-06"], e6.UNCONFIRMED, IMAGE_ABSENT)


def test_decision2_no_image_field_fails() -> None:
    _verdict(_judge(_pf06(image_id=_DROP))["PF-06"], e6.FAIL, IMAGE_NOT_SHOWN)


@pytest.mark.parametrize(
    "image",
    [
        "",
        "busybox",
        "busybox@sha256:" + "6" * 64,
        "6" * 64,
        "sha256:" + "6" * 63,
        "sha256:" + "6" * 65,
        "sha256:" + "A" * 64,
        "SHA256:" + "6" * 64,
        "sha256:" + "6" * 64 + "\n",
        " sha256:" + "6" * 64,
        "null",
        False,
        0,
        5,
        ["sha256:" + "6" * 64],
        {"id": "sha256:" + "6" * 64},
    ],
)
def test_decision2_a_malformed_image_id_fails(image: Any) -> None:
    _verdict(_judge(_pf06(image_id=image))["PF-06"], e6.FAIL, IMAGE_MALFORMED)
    _verdict(_judge(_pf06(image_id=image), approval=None)["PF-06"], e6.FAIL, IMAGE_MALFORMED)


def test_decision2_another_image_still_fails() -> None:
    _verdict(
        _judge(_pf06(image_id=OTHER_IMAGE))["PF-06"],
        e6.FAIL,
        "the temporary container's image is not the approved work image",
    )


def test_decision2_the_approved_image_without_an_approval_is_unconfirmed() -> None:
    assert _judge(fx.good_items(), approval=None)["PF-06"].result == e6.UNCONFIRMED


# ---------------------------------------------------------------- decision 3


def test_decision3_a_mismatched_approval_stays_a_bounds_error() -> None:
    import dataclasses

    widened = dataclasses.replace(_approval(), ipc_group_roles=frozenset({"p1", "p2", "ds"}))
    with pytest.raises(e6.BoundsError, match="not an approved one"):
        e6.judge_preflight(fx.good_items(), widened, ledger=fx.good_ledger())

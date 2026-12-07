"""W59 addendum (C02 T17-F5): a malformed count in collected text is a
closed verdict (FAIL or UNCONFIRMED), never an exception and never a PASS.
Only the ASCII digits 0-9 are a number: a superscript two, an
Arabic-Indic or a full-width digit, or any other character that
``str.isdigit()`` or ``\\d`` accepts is not.

- tmpfs (``judge_tmpfs_limit``, ``written_mib``): ``str.isdigit()`` let
  a superscript two through to ``int()`` (ValueError) and Arabic-Indic
  "16" through as 16 (PASS);
- RES-PIDS (``e6_cases._pids``): W53 made ``forked`` ASCII and the limit
  exact, but a digit string longer than ``int()`` takes (4300 digits)
  still raised;
- PF-01 (``_check_kernel``), found by the sweep for the same class: ``\\d``
  took Arabic-Indic "6.8" as kernel 6.8, and a long release raised.

Every value is synthetic.
"""

from __future__ import annotations

from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_independent as ind

LIMIT_MIB = 16
TMPFS = (
    "mount=tmpfs /tmp tmpfs rw,nosuid,nodev,noexec,size=16384k 0 0\n"
    "probe=ok\nresult=enospc\nwritten_mib={}"
)
NOT_A_NUMBER = ("the amount is not a number",)
NOT_SHOWN = ("the fork limit was not shown",)
NOT_64 = ("the pids limit is not the approved 64",)
NO_RELEASE = ("no kernel release",)
PIDS = {"forked": "1", "limit": "64", "stopped_by": "EAGAIN"}
TRACEPOINTS = sorted(e6.REQUIRED_TRACEPOINTS)
BIG = "9" * 5000  # longer than int() takes (CPython: 4300 digits)

# every character that str.isdigit() accepts, other than 0-9
NON_ASCII_DIGITS = tuple(
    chr(c) for c in range(0x110000) if chr(c).isdigit() and chr(c) not in "0123456789"
)
# a few by name, for readable failures
SUPERSCRIPT_TWO = "\u00b2"
ARABIC_INDIC = "\u0661\u0666"  # 16
EXTENDED_ARABIC_INDIC = "\u06f1\u06f6"  # 16
FULL_WIDTH = "\uff11\uff16"  # 16
MATH_BOLD = "\U0001d7cf\U0001d7d4"  # 16


def _tmpfs(written: str) -> Any:
    return e6.judge_tmpfs_limit(TMPFS.format(written), limit_mib=LIMIT_MIB)


def _tmpfs_independent(written: str) -> Any:
    x = ind.IndependentExecution("run-1", "i-tmpfs", "DQ-8-TMPFS", TMPFS.format(written))
    criteria = {"limit_mib": LIMIT_MIB}
    return ind.judge_independent(x, criteria, run_id="run-1", environment_id="env")


def _pids(**change: Any) -> Any:
    return cases.judge_isolation("RES-PIDS", {**PIDS, **change})


def _pids_independent(**change: Any) -> Any:
    x = ind.IndependentExecution("run-1", "i-pids", "RES-PIDS", {**PIDS, **change})
    return ind.judge_independent(x, {}, run_id="run-1", environment_id="env")


def _kernel(release: Any) -> Any:
    return e6.judge_preflight({"PF-01": {"release": release, "tracepoints": TRACEPOINTS}})["PF-01"]


def test_the_sweep_found_characters_isdigit_takes() -> None:
    """The sweep is not empty and holds the named ones."""
    for c in (SUPERSCRIPT_TWO, ARABIC_INDIC[0], FULL_WIDTH[0], MATH_BOLD[0]):
        assert c in NON_ASCII_DIGITS
    assert len(NON_ASCII_DIGITS) > 500


# ---------------------------------------------------------------- C02's own values


@pytest.mark.parametrize(
    ("written", "result"),
    [("16", e6.PASS), (ARABIC_INDIC, e6.UNCONFIRMED), (SUPERSCRIPT_TWO, e6.UNCONFIRMED)],
)
def test_c02_t17_f5_tmpfs_values(written: str, result: str) -> None:
    """C02 T17 ``repro_exceptions.py``: "16" PASS, "\u0661\u0666" PASSED (now not a
    number), "\u00b2" raised ValueError (now not a number)."""
    assert _tmpfs(written).result == result
    assert _tmpfs_independent(written).result == result


@pytest.mark.parametrize(
    ("change", "result"),
    [
        ({"limit": "64"}, e6.PASS),
        ({"limit": ""}, e6.FAIL),
        ({"limit": "6" + SUPERSCRIPT_TWO}, e6.FAIL),
        ({"forked": SUPERSCRIPT_TWO}, e6.FAIL),
    ],
)
def test_c02_t17_f5_res_pids_values(change: dict[str, str], result: str) -> None:
    """C02 T17 ``repro_exceptions.py``: the RES-PIDS values that raised
    ValueError are FAILS."""
    assert _pids(**change).result == result
    assert _pids_independent(**change).result == result


# ---------------------------------------------------------------- tmpfs written_mib


@pytest.mark.parametrize(
    ("written", "result"),
    [
        ("16", e6.PASS),
        ("15", e6.PASS),
        ("016", e6.PASS),
        ("0" * 16 + "16", e6.PASS),  # 18 digits: still a count
        ("14", e6.FAIL),
        ("17", e6.FAIL),
        ("9" * 18, e6.FAIL),
    ],
)
def test_tmpfs_ascii_counts_are_judged(written: str, result: str) -> None:
    verdict = _tmpfs(written)
    assert verdict.result == result, (written, verdict)
    if result == e6.PASS:
        assert verdict.values == {"written_mib": int(written)}
    else:
        assert verdict.reasons == (f"{int(written)} MiB written: not the 16 MiB boundary",)


@pytest.mark.parametrize(
    "written",
    [
        "",
        SUPERSCRIPT_TWO,
        "6" + SUPERSCRIPT_TWO,
        ARABIC_INDIC,
        EXTENDED_ARABIC_INDIC,
        FULL_WIDTH,
        MATH_BOLD,
        "1" + ARABIC_INDIC[1],
        "+16",
        "-0",
        " 16",
        "1_6",
        "0x10",
        "16.0",
        "1e1",
        "0" * 17 + "16",  # 19 digits
        "9" * 19,
        BIG,
        "0" * 4999 + "16",
    ],
)
def test_tmpfs_a_malformed_amount_is_not_a_number(written: str) -> None:
    verdict = _tmpfs(written)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, NOT_A_NUMBER), written[:40]
    verdict = _tmpfs_independent(written)
    assert (verdict.result, verdict.reasons) == (e6.UNCONFIRMED, NOT_A_NUMBER), written[:40]


def test_tmpfs_no_non_ascii_digit_is_a_number() -> None:
    """Every character ``str.isdigit()`` takes, alone, doubled and after an
    ASCII "1": never a PASS, never an exception, always "not a number"."""
    wrong = {}
    for c in NON_ASCII_DIGITS:
        for written in (c, c * 2, "1" + c, c + "6"):
            try:
                verdict = _tmpfs(written)
            except Exception as exc:  # noqa: BLE001 -- the defect being tested
                wrong[written] = type(exc).__name__
                continue
            if (verdict.result, verdict.reasons) != (e6.UNCONFIRMED, NOT_A_NUMBER):
                wrong[written] = verdict.result
    assert wrong == {}


# ---------------------------------------------------------------- RES-PIDS


@pytest.mark.parametrize(
    ("forked", "result"),
    [("1", e6.PASS), ("64", e6.PASS), ("0" * 16 + "64", e6.PASS), ("65", e6.FAIL)],
)
def test_res_pids_ascii_forked_is_judged(forked: str, result: str) -> None:
    assert _pids(forked=forked).result == result
    assert _pids_independent(forked=forked).result == result


@pytest.mark.parametrize(
    "forked",
    [
        "",
        SUPERSCRIPT_TWO,
        ARABIC_INDIC[0],
        FULL_WIDTH[1],
        MATH_BOLD[0],
        "+1",
        " 1",
        "1.0",
        "0" * 17 + "64",  # 19 digits
        "9" * 19,
        BIG,
        "0" * 5000 + "1",
    ],
)
def test_res_pids_a_malformed_forked_is_not_shown(forked: str) -> None:
    verdict = _pids(forked=forked)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, NOT_SHOWN), forked[:40]
    assert _pids_independent(forked=forked).result == e6.FAIL


@pytest.mark.parametrize(
    "limit",
    ["", "6" + SUPERSCRIPT_TWO, "\u0666\u0664", "\uff16\uff14", "064", " 64", "64.0", BIG],
)
def test_res_pids_a_malformed_limit_is_not_the_approved_64(limit: str) -> None:
    verdict = _pids(limit=limit)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, NOT_64), limit[:40]


def test_res_pids_no_non_ascii_digit_is_a_count() -> None:
    wrong = {}
    for c in NON_ASCII_DIGITS:
        for key, want in (("forked", NOT_SHOWN), ("limit", NOT_64)):
            for value in (c, "6" + c):
                try:
                    verdict = _pids(**{key: value})
                except Exception as exc:  # noqa: BLE001 -- the defect being tested
                    wrong[(key, value)] = type(exc).__name__
                    continue
                if (verdict.result, verdict.reasons) != (e6.FAIL, want):
                    wrong[(key, value)] = verdict.result
    assert wrong == {}


# ---------------------------------------------------------------- PF-01 kernel release


@pytest.mark.parametrize(
    "release", ["6.8.0-45-generic", "5.14.0", "5.14", "123456789.1", "5.000000014"]
)
def test_pf01_an_ascii_release_of_5_14_or_later_passes(release: str) -> None:
    assert _kernel(release).result == e6.PASS


@pytest.mark.parametrize("release", ["5.13.0", "4.19.1", "5.000000013"])
def test_pf01_an_older_release_fails(release: str) -> None:
    verdict = _kernel(release)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, (f"kernel {release} is older than 5.14",))


@pytest.mark.parametrize(
    "release",
    [
        "\u0666.\u0668.0",  # Arabic-Indic 6.8.0
        "6.\u0668",
        "\uff16.\uff18",
        "5.\u0661\u0664",
        "6.8.\u0660-generic",
        "6.8.0-\u00e9",
        "6.1234567890",  # a 10-digit minor number
        "1234567890.1",
        "6." + BIG,
        BIG + ".1",
        "",
        "6",
    ],
)
def test_pf01_a_malformed_release_is_no_kernel_release(release: str) -> None:
    verdict = _kernel(release)
    assert (verdict.result, verdict.reasons) == (e6.FAIL, NO_RELEASE), release[:40]


def test_pf01_no_non_ascii_digit_is_a_kernel_number() -> None:
    wrong = {}
    for c in NON_ASCII_DIGITS:
        for release in (f"{c}.14", f"6.{c}", f"6.1{c}", f"6.8.{c}"):
            try:
                verdict = _kernel(release)
            except Exception as exc:  # noqa: BLE001 -- the defect being tested
                wrong[release] = type(exc).__name__
                continue
            if (verdict.result, verdict.reasons) != (e6.FAIL, NO_RELEASE):
                wrong[release] = verdict.result
    assert wrong == {}

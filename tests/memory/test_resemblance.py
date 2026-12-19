"""Fact resemblance: identifiers with digits (course codes, module numbers) tell Facts apart."""

from __future__ import annotations

from memory.text import resemblance
from memory.lint import RESEMBLES


def test_different_courses_do_not_resemble() -> None:
    """Seen in the operator's workspace, 2026-12-19: these scored 1.0."""
    assert resemblance("用户已学完 XCS236 Module 5。", "用户已学完 XCS229 Module 3。") < RESEMBLES


def test_same_course_later_module_still_asks() -> None:
    assert resemblance("用户已学完 XCS236 Module 5。", "用户已学完 XCS236 Module 9。") >= RESEMBLES


def test_calibration_pair_still_resembles() -> None:
    assert resemblance("这周每天只有 30 分钟学习时间", "下周开始每天有一小时学习时间") >= RESEMBLES


def test_identical_codes_resemble() -> None:
    assert resemblance("Use Python 3.11 for PS2", "Use Python 3.11 for PS2 tests") >= RESEMBLES

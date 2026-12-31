"""Tests for token hygiene features: --compact flow, score calculation, status columns."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write(path: Path, content: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# WORKSPACE.md compact append
# ---------------------------------------------------------------------------


class TestWorkspaceSummaryAppend:
    def test_append_to_existing_workspace(self, tmp_path):
        from koteguard.cli import _append_workspace_summary

        workspace = _write(tmp_path / ".kote/WORKSPACE.md", "# Existing\n")
        _append_workspace_summary("Implemented login screen", project_root=tmp_path)
        content = workspace.read_text(encoding="utf-8")
        assert content.startswith("# Existing")
        assert "Session Summary" in content
        assert "Implemented login screen" in content

    def test_append_creates_new_workspace(self, tmp_path):
        from koteguard.cli import _append_workspace_summary

        _append_workspace_summary("First decision: MVVM", project_root=tmp_path)
        content = (tmp_path / ".kote/WORKSPACE.md").read_text(encoding="utf-8")
        assert content.startswith("# KoteGuard Knowledge Base")
        assert "Session Summary" in content
        assert "First decision: MVVM" in content


# ---------------------------------------------------------------------------
# Token hygiene score in validation report
# ---------------------------------------------------------------------------


class TestTokenHygieneScore:
    def test_low_pressure_for_new_session(self, tmp_path):
        from koteguard.validation import ValidationResult, render_validation_report

        plan_result = ValidationResult()
        changes_result = ValidationResult()
        created_at = datetime.now(tz=UTC) - timedelta(minutes=30)

        with patch("koteguard.validation.read_session_audit", return_value=[]):
            report = render_validation_report(
                session_id="tok-01",
                plan_result=plan_result,
                changes_result=changes_result,
                skills_result=None,
                worktree_path=tmp_path,
                plan_path=tmp_path / "PLAN.md",
                created_at=created_at,
            )

        assert "Session Age Guidance" in report
        assert "Low" in report
        assert "m" in report  # age in minutes

    def test_high_pressure_for_old_session(self, tmp_path):
        from koteguard.validation import ValidationResult, render_validation_report

        plan_result = ValidationResult()
        changes_result = ValidationResult()
        created_at = datetime.now(tz=UTC) - timedelta(days=2)

        with patch("koteguard.validation.read_session_audit", return_value=[]):
            report = render_validation_report(
                session_id="tok-02",
                plan_result=plan_result,
                changes_result=changes_result,
                skills_result=None,
                worktree_path=tmp_path,
                plan_path=tmp_path / "PLAN.md",
                created_at=created_at,
            )

        assert "High" in report
        assert "compact" in report.lower() or "WORKSPACE" in report

    def test_medium_pressure(self, tmp_path):
        from koteguard.validation import ValidationResult, render_validation_report

        plan_result = ValidationResult()
        changes_result = ValidationResult()
        created_at = datetime.now(tz=UTC) - timedelta(hours=6)

        with patch("koteguard.validation.read_session_audit", return_value=[]):
            report = render_validation_report(
                session_id="tok-03",
                plan_result=plan_result,
                changes_result=changes_result,
                skills_result=None,
                worktree_path=tmp_path,
                plan_path=tmp_path / "PLAN.md",
                created_at=created_at,
            )

        assert "Medium" in report


# ---------------------------------------------------------------------------
# Status table columns
# ---------------------------------------------------------------------------


class TestActualAgeReport:
    @pytest.mark.parametrize("plan_size", [30, 12000])
    def test_size_not_misrepresented_as_token_pressure(self, tmp_path, plan_size):
        from koteguard.validation import ValidationResult, render_validation_report

        plan = _write(tmp_path / "PLAN.md", "x" * plan_size)
        with patch("koteguard.validation.read_session_audit", return_value=[]):
            report = render_validation_report(
                session_id="tok-size",
                plan_result=ValidationResult(),
                changes_result=ValidationResult(),
                skills_result=None,
                worktree_path=tmp_path,
                plan_path=plan,
            )
        assert "Age-based Reminder:** Unknown" in report
        assert "not a token measurement" in report

    def test_warnings_do_not_look_like_test_pass(self, tmp_path):
        from koteguard.validation import ValidationResult, render_validation_report

        changes = ValidationResult()
        changes.add_warning("Task completion is not verified")
        with patch("koteguard.validation.read_session_audit", return_value=[]):
            report = render_validation_report(
                session_id="tok-warn",
                plan_result=ValidationResult(),
                changes_result=changes,
                skills_result=None,
                worktree_path=tmp_path,
                plan_path=tmp_path / "PLAN.md",
            )
        assert "Change Analysis (heuristic): WARNINGS" in report
        assert "no acceptance tests are executed" in report

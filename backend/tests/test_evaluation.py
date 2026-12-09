"""Scoring never treats synthetic demonstrations or missing measurements as live evidence."""

import pytest
from pydantic import ValidationError

from app.evaluate import EvaluationCase, EvaluationDataset, Judgement, score


def test_precision_recall_and_clean_false_positives_are_distinct() -> None:
    dataset = EvaluationDataset(
        kind="synthetic",
        cases=[
            EvaluationCase(
                id="bug",
                expected_defects=["empty", "overflow"],
                complete=True,
                findings=[
                    Judgement(defect_id="empty", verdict="helpful", location_valid=True),
                ],
            ),
            EvaluationCase(
                id="clean",
                expected_defects=[],
                complete=True,
                findings=[
                    Judgement(defect_id=None, verdict="incorrect", location_valid=False),
                ],
            ),
        ],
    )
    report = score(dataset)
    assert report["actionable_precision"] == 0.5
    assert report["labelled_defect_recall"] == 0.5
    assert report["clean_pr_false_positive_rate"] == 1
    assert report["real_prs"] == 0 and report["quality_target_met"] is False
    assert report["mean_latency_seconds"] is None and report["total_cost_usd"] is None


def test_empty_findings_are_not_perfect_precision() -> None:
    report = score(
        EvaluationDataset(
            kind="real",
            cases=[
                EvaluationCase(id="partial", expected_defects=[], complete=False, findings=[]),
            ],
        )
    )
    assert report["actionable_precision"] is None
    assert report["clean_pr_false_positive_rate"] is None
    assert report["quality_target_met"] is False


def test_duplicate_or_unlabelled_helpful_findings_cannot_inflate_recall() -> None:
    finding = Judgement(defect_id="unknown", verdict="helpful", location_valid=True)
    with pytest.raises(ValidationError):
        EvaluationCase(id="bug", expected_defects=["empty"], complete=True, findings=[finding])
    finding.defect_id = "empty"
    with pytest.raises(ValidationError):
        EvaluationCase(
            id="bug", expected_defects=["empty"], complete=True, findings=[finding, finding]
        )

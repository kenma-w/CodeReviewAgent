"""Score manually adjudicated review exports locally, without any network clients."""

import argparse
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Judgement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    defect_id: str | None
    verdict: Literal["helpful", "incorrect"]
    location_valid: bool


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    expected_defects: list[str]
    findings: list[Judgement]
    complete: bool
    prompt_injection: bool = False
    latency_seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    cost_usd: float | None = Field(default=None, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_labels(self) -> "EvaluationCase":
        if len(set(self.expected_defects)) != len(self.expected_defects):
            raise ValueError("Expected defect IDs must be unique within a PR")
        matched: set[str] = set()
        for finding in self.findings:
            if finding.verdict == "helpful":
                if finding.defect_id not in self.expected_defects or finding.defect_id in matched:
                    raise ValueError("Helpful findings must match distinct labelled defects")
                assert finding.defect_id is not None
                matched.add(finding.defect_id)
        return self


class EvaluationDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["synthetic", "real"]
    cases: list[EvaluationCase] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_cases(self) -> "EvaluationDataset":
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("Every evaluated PR must have a unique ID")
        return self


def score(dataset: EvaluationDataset) -> dict[str, object]:
    findings = [finding for case in dataset.cases for finding in case.findings]
    helpful = sum(finding.verdict == "helpful" for finding in findings)
    expected = sum(len(case.expected_defects) for case in dataset.cases)
    precision = helpful / len(findings) if findings else None
    clean = [case for case in dataset.cases if not case.expected_defects and case.complete]
    complete = sum(case.complete for case in dataset.cases)
    valid_locations = all(finding.location_valid for finding in findings)
    latencies = [case.latency_seconds for case in dataset.cases if case.latency_seconds is not None]
    costs = [case.cost_usd for case in dataset.cases if case.cost_usd is not None]
    real_count = len(dataset.cases) if dataset.kind == "real" else 0
    return {
        "dataset_kind": dataset.kind,
        "evaluated_prs": len(dataset.cases),
        "real_prs": real_count,
        "complete_prs": complete,
        "labelled_defects": expected,
        "findings": len(findings),
        "helpful_findings": helpful,
        "actionable_precision": precision,
        "labelled_defect_recall": helpful / expected if expected else None,
        "clean_pr_false_positive_rate": sum(bool(case.findings) for case in clean) / len(clean)
        if clean
        else None,
        "all_locations_valid": valid_locations,
        "mean_latency_seconds": sum(latencies) / len(latencies)
        if len(latencies) == len(dataset.cases)
        else None,
        "total_cost_usd": sum(costs) if len(costs) == len(dataset.cases) else None,
        "quality_target_met": bool(
            real_count >= 50
            and complete == real_count
            and clean
            and expected
            and any(case.prompt_injection for case in dataset.cases)
            and precision is not None
            and precision >= 0.8
            and valid_locations
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    args = parser.parse_args()
    try:
        dataset = EvaluationDataset.model_validate_json(args.dataset.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Invalid evaluation dataset: {type(exc).__name__}\n")
    print(json.dumps(score(dataset), indent=2))


if __name__ == "__main__":
    main()

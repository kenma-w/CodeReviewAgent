"""Canonical findings and application validation of actual diff locations."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.services.diffs import NormalizedFile, validate_path


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Category(StrEnum):
    CORRECTNESS = "correctness"
    SECURITY = "security"
    PERFORMANCE = "performance"
    RELIABILITY = "reliability"
    MAINTAINABILITY = "maintainability"


NonEmptyText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_path: str
    line_start: int = Field(gt=0, strict=True)
    line_end: int = Field(gt=0, strict=True)
    side: Literal["LEFT", "RIGHT"]
    severity: Severity
    category: Category
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    explanation: NonEmptyText
    recommendation: NonEmptyText
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False, strict=True)

    @field_validator("file_path")
    @classmethod
    def check_path(cls, value: str) -> str:
        return validate_path(value)

    @model_validator(mode="after")
    def check_range(self) -> "Finding":
        if self.line_end < self.line_start or self.line_end - self.line_start > 49:
            raise ValueError("Finding range must span between 1 and 50 lines")
        return self


class FileAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: NonEmptyText
    findings: list[Finding] = Field(max_length=50)


def validate_locations(analysis: FileAnalysis, file: NormalizedFile) -> FileAnalysis:
    """JSON validity alone cannot establish that a model's location exists in the diff."""
    unique: list[Finding] = []
    seen: set[tuple[str, int, int, str, str]] = set()
    for finding in analysis.findings:
        locations = set(range(finding.line_start, finding.line_end + 1))
        if (
            file.skip_reason
            or finding.file_path != file.path
            or not locations.issubset(file.lines[finding.side])
            or not locations.intersection(file.changed[finding.side])
        ):
            raise ValueError("Finding does not refer to a changed location in the reviewed file")
        key = (
            finding.file_path,
            finding.line_start,
            finding.line_end,
            finding.side,
            finding.title.casefold(),
        )
        if key not in seen:
            seen.add(key)
            unique.append(finding)
    return analysis.model_copy(update={"findings": unique})

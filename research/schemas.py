"""Validated model output shared by all experimental conditions."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Statement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=80)
    type: Literal["documented_position", "hypothetical_action"]
    text: str = Field(min_length=1, max_length=4000)
    citation_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def documented_needs_evidence(self):
        if self.type == "documented_position" and not self.citation_ids:
            raise ValueError("documented positions require at least one citation")
        return self


class StakeholderOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stakeholder_id: str
    statements: list[Statement]


class SimulationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario_id: str
    stakeholders: list[StakeholderOutput]

    def validate_experiment(self, expected: list[str], passage_ids: set[str], scenario_id: str | None = None) -> None:
        if scenario_id is not None and self.scenario_id != scenario_id:
            raise ValueError(f"scenario_id must be {scenario_id!r}; received {self.scenario_id!r}")
        actual = [s.stakeholder_id for s in self.stakeholders]
        if actual != expected:
            raise ValueError(f"stakeholders must be exactly {expected}; received {actual}")
        statement_ids = [x.id for s in self.stakeholders for x in s.statements]
        if len(statement_ids) != len(set(statement_ids)):
            raise ValueError("statement IDs must be unique across the response")
        unknown = sorted({c for s in self.stakeholders for x in s.statements for c in x.citation_ids} - passage_ids)
        if unknown:
            raise ValueError(f"unknown citation IDs: {unknown}")


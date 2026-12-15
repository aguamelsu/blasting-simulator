"""Research access for notebooks: ``from abc_pipeline import research`` (see docs/M7_RESEARCH_ACCESS.md)."""

from __future__ import annotations

from .database import (ApprovalMissing, IntegrityError, ResearchError, SpecificationError, UnsupportedRequest,
                       ValidatedDataset, explore, open_snapshot, reproduce, validated)
from .export import check_export
from .specs import SPECS, VARIABLES, AnalysisSpec

__all__ = ["ApprovalMissing", "IntegrityError", "ResearchError", "SpecificationError", "UnsupportedRequest",
           "ValidatedDataset", "AnalysisSpec", "SPECS", "VARIABLES", "explore", "open_snapshot", "reproduce",
           "validated", "check_export"]

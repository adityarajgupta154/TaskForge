"""Validation gates, JUnit parser, and Validator orchestrator."""

from app.validation.gates import (
    BaseGate,
    BaselineHealthGate,
    DeterminismFlakinessGate,
    FailToPassGate,
    GateOutcome,
    IsolationGate,
    NoRegressionGate,
    PatchAppliesGate,
    ReferencePassesGate,
    TaskContext,
)
from app.validation.parser import ParsedTestSuite, TestCaseResult, parse_junit_xml
from app.validation.validator import ValidationReport, Validator

__all__ = [
    "BaseGate",
    "BaselineHealthGate",
    "DeterminismFlakinessGate",
    "FailToPassGate",
    "GateOutcome",
    "IsolationGate",
    "NoRegressionGate",
    "ParsedTestSuite",
    "PatchAppliesGate",
    "ReferencePassesGate",
    "TaskContext",
    "TestCaseResult",
    "ValidationReport",
    "Validator",
    "parse_junit_xml",
]

"""Pytest JUnit XML and Jest JSON test result parsers."""

import json
import re
import xml.etree.ElementTree as ET
from pydantic import BaseModel

_COLLECTION_ERROR_MARKERS = (
    "ImportError",
    "ModuleNotFoundError",
    "SyntaxError",
    "IndentationError",
    "collection failure",
    "ERROR collecting",
    "Cannot find module",
    "Module not found",
    "Test suite failed to run",
    "Unable to compile TypeScript",
)
_TS_DIAG_RE = re.compile(r"\bTS\d{4}:")


class TestCaseResult(BaseModel):
    """Single parsed pytest test case outcome."""

    nodeid: str
    classname: str
    name: str
    status: str  # passed | failed | error | skipped
    duration_sec: float = 0.0
    message: str = ""


class ParsedTestSuite(BaseModel):
    """Aggregated JUnit XML test suite summary."""

    total: int
    passed: int
    failed: int
    errors: int
    skipped: int
    duration_sec: float
    cases: list[TestCaseResult]
    has_import_or_collection_error: bool = False

    def status_map(self) -> dict[str, str]:
        """Return deterministic mapping of nodeid -> status for flakiness comparison."""
        return {case.nodeid: case.status for case in sorted(self.cases, key=lambda c: c.nodeid)}


def _contains_collection_error(text: str) -> bool:
    return any(marker in text for marker in _COLLECTION_ERROR_MARKERS) or bool(_TS_DIAG_RE.search(text))


def parse_junit_xml(xml_bytes: bytes, *, stdout: str = "", stderr: str = "") -> ParsedTestSuite:
    """Parse pytest JUnit XML output into structured per-test results."""
    try:
        root = ET.fromstring(xml_bytes.decode("utf-8", errors="replace"))
    except ET.ParseError as exc:
        raise ValueError(f"Invalid JUnit XML output: {exc}") from exc

    suites = root.findall("testsuite") if root.tag == "testsuites" else [root]
    cases: list[TestCaseResult] = []
    passed = failed = errors = skipped = 0
    total_time = 0.0
    has_collection_error = _contains_collection_error(stdout) or _contains_collection_error(stderr)

    for suite in suites:
        total_time += float(suite.attrib.get("time", 0.0) or 0.0)
        for tc in suite.findall("testcase"):
            classname = tc.attrib.get("classname", "")
            name = tc.attrib.get("name", "")
            nodeid = f"{classname}::{name}" if classname else name
            duration = float(tc.attrib.get("time", 0.0) or 0.0)

            failure_el = tc.find("failure")
            error_el = tc.find("error")
            skipped_el = tc.find("skipped")

            if error_el is not None:
                status = "error"
                errors += 1
                msg = (error_el.attrib.get("message", "") + "\n" + (error_el.text or "")).strip()
                if _contains_collection_error(msg):
                    has_collection_error = True
            elif failure_el is not None:
                status = "failed"
                failed += 1
                msg = (failure_el.attrib.get("message", "") + "\n" + (failure_el.text or "")).strip()
                if _contains_collection_error(msg):
                    has_collection_error = True
            elif skipped_el is not None:
                status = "skipped"
                skipped += 1
                msg = skipped_el.attrib.get("message", "")
            else:
                status = "passed"
                passed += 1
                msg = ""

            cases.append(
                TestCaseResult(
                    nodeid=nodeid,
                    classname=classname,
                    name=name,
                    status=status,
                    duration_sec=duration,
                    message=msg[:1000],
                )
            )

    return ParsedTestSuite(
        total=len(cases),
        passed=passed,
        failed=failed,
        errors=errors,
        skipped=skipped,
        duration_sec=round(total_time, 4),
        cases=cases,
        has_import_or_collection_error=has_collection_error,
    )


def _normalize_jest_file(raw_name: str) -> str:
    norm = raw_name.replace("\\", "/")
    for marker in ("/tests_hidden/", "/tests/", "/src/"):
        if marker in norm:
            return norm.split(marker, 1)[1] if marker == "/src/" else marker.strip("/") + "/" + norm.split(marker, 1)[1]
    return norm.rsplit("/", 1)[-1] if "/" in norm else norm


def parse_jest_json(json_bytes: bytes, *, stdout: str = "", stderr: str = "") -> ParsedTestSuite:
    """Parse Jest `--json --outputFile=...` output into structured per-test results."""
    try:
        payload = json.loads(json_bytes.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid Jest JSON output: {exc}") from exc

    if not isinstance(payload, dict) or "testResults" not in payload:
        raise ValueError("Invalid Jest JSON output: missing 'testResults' field.")

    cases: list[TestCaseResult] = []
    passed = failed = errors = skipped = 0
    total_ms = 0.0
    has_collection_error = _contains_collection_error(stdout) or _contains_collection_error(stderr)

    for suite in payload.get("testResults", []):
        raw_name = str(suite.get("name", "jest-suite"))
        classname = _normalize_jest_file(raw_name)
        s_start = float(suite.get("startTime") or 0.0)
        s_end = float(suite.get("endTime") or s_start)
        if s_end >= s_start > 0:
            total_ms += s_end - s_start

        assertions = suite.get("assertionResults") or []
        suite_msg = str(suite.get("message") or "").strip()
        if suite_msg and _contains_collection_error(suite_msg):
            has_collection_error = True

        # Compile / syntax / module-resolution failures produce zero assertionResults with status="failed"
        if not assertions and str(suite.get("status", "")) == "failed":
            errors += 1
            has_collection_error = True
            cases.append(
                TestCaseResult(
                    nodeid=f"{classname}::__suite_error__",
                    classname=classname,
                    name="__suite_error__",
                    status="error",
                    duration_sec=0.0,
                    message=suite_msg[:1000] or "Jest test suite failed to run.",
                )
            )
            continue

        for assertion in assertions:
            full_name = str(assertion.get("fullName") or assertion.get("title") or "test")
            title = str(assertion.get("title") or full_name)
            raw_status = str(assertion.get("status") or "failed").lower()
            dur_ms = float(assertion.get("duration") or 0.0)
            failure_msgs = "\n".join(str(m) for m in (assertion.get("failureMessages") or []))
            if _contains_collection_error(failure_msgs):
                has_collection_error = True

            if raw_status == "passed":
                status = "passed"
                passed += 1
                msg = ""
            elif raw_status in ("pending", "skipped", "todo", "disabled"):
                status = "skipped"
                skipped += 1
                msg = raw_status
            else:
                status = "failed"
                failed += 1
                msg = failure_msgs[:1000]

            cases.append(
                TestCaseResult(
                    nodeid=f"{classname}::{full_name}",
                    classname=classname,
                    name=title,
                    status=status,
                    duration_sec=round(dur_ms / 1000.0, 4),
                    message=msg,
                )
            )

    return ParsedTestSuite(
        total=len(cases),
        passed=passed,
        failed=failed,
        errors=errors,
        skipped=skipped,
        duration_sec=round(total_ms / 1000.0, 4),
        cases=cases,
        has_import_or_collection_error=has_collection_error,
    )

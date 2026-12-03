"""Unit tests for pytest JUnit XML parser."""

import pytest

from app.validation.parser import parse_junit_xml


def test_parse_junit_xml_passed_and_failed() -> None:
    """Parser counts passed, failed, skipped cases and builds sorted status map."""
    xml = b"""<?xml version="1.0" encoding="utf-8"?>
    <testsuites>
      <testsuite name="pytest" tests="3" failures="1" errors="0" skipped="1" time="0.25">
        <testcase classname="tests.test_a" name="test_ok" time="0.10" />
        <testcase classname="tests.test_a" name="test_fail" time="0.10">
          <failure message="assert 404 == 200">AssertionError: assert 404 == 200</failure>
        </testcase>
        <testcase classname="tests.test_a" name="test_skip" time="0.05">
          <skipped message="not applicable" />
        </testcase>
      </testsuite>
    </testsuites>"""

    suite = parse_junit_xml(xml)
    assert suite.total == 3
    assert suite.passed == 1
    assert suite.failed == 1
    assert suite.errors == 0
    assert suite.skipped == 1
    assert suite.has_import_or_collection_error is False
    assert suite.status_map() == {
        "tests.test_a::test_fail": "failed",
        "tests.test_a::test_ok": "passed",
        "tests.test_a::test_skip": "skipped",
    }


def test_parse_junit_xml_detects_import_and_collection_errors() -> None:
    """Collection/ImportError in testcase error marks has_import_or_collection_error=True."""
    xml = b"""<?xml version="1.0" encoding="utf-8"?>
    <testsuite name="pytest" tests="1" failures="0" errors="1" time="0.01">
      <testcase classname="" name="tests_hidden.test_discount">
        <error message="collection failure">ModuleNotFoundError: No module named 'app.services.discount'</error>
      </testcase>
    </testsuite>"""

    suite = parse_junit_xml(xml)
    assert suite.errors == 1
    assert suite.has_import_or_collection_error is True


def test_parse_junit_xml_invalid_xml_raises() -> None:
    """Malformed XML raises ValueError cleanly."""
    with pytest.raises(ValueError, match="Invalid JUnit XML"):
        parse_junit_xml(b"<not-valid-xml")

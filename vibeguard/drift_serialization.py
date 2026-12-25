"""JSON-compatible drift report serialization."""

from typing import Any, Dict


def report_to_dict(report: Any) -> Dict[str, Any]:
    return {
        "status": report.status or ("FAIL" if report.has_blocking_errors else "WARNING" if report.warning_count else "PASS"),
        "coverage": report.coverage,
        "total_findings": report.total_findings,
        "critical_count": report.critical_count,
        "error_count": report.error_count,
        "warning_count": report.warning_count,
        "has_blocking_errors": report.has_blocking_errors,
        "has_baseline": report.has_baseline,
        "baseline_timestamp": report.baseline_timestamp,
        "baseline_files_count": report.baseline_files_count,
        "baseline_symbols_count": report.baseline_symbols_count,
        "findings": [
            {
                "category": finding.category,
                "severity": finding.severity,
                "file_path": finding.file_path,
                "line_number": finding.line_number,
                "title": finding.title,
                "message": finding.message,
                "remediation": finding.remediation,
            }
            for finding in report.findings
        ],
    }


def audit_metadata(current, baseline, selected, config, findings):
    import fnmatch

    applied, incompatible = set(), set()
    for rule in config.rules:
        for path, info in current.files.items():
            if rule.target_patterns and not any(fnmatch.fnmatch(path, p) for p in rule.target_patterns):
                continue
            if rule.rule_type == "max_complexity" and info["language"] != "python":
                incompatible.add(rule.id)
            else:
                applied.add(rule.id)
    if incompatible:
        from .drift import DriftFinding
        for rule_id in sorted(incompatible):
            findings.append(DriftFinding("unsupported_rule", "error", ".", None,
                                         f"Rule {rule_id} unavailable for selected language",
                                         "Complexity is only measured for Python.",
                                         "Restrict the rule to Python files."))
    failures = sum("syntax_error" in f.title for f in findings)
    if incompatible:
        status = "INCOMPLETE"
    elif any(f.severity in ("critical", "error") for f in findings):
        status = "FAIL"
    elif findings:
        status = "WARNING"
    elif selected is not None and not selected:
        status = "SKIPPED"
    else:
        status = "PASS"
    tracked = set(baseline.files) if baseline else set()
    contracts = sum(1 for path in tracked if selected is None or path in selected
                    for symbol in baseline.files[path].get("symbols", []) if symbol.get("is_exported", True))
    return status, dict(discovered=current.discovered, ignored=current.ignored,
                        selected=len(selected) if selected is not None else current.total_files,
                        analyzed=current.total_files, read_errors=0, parser_errors=failures,
                        rules_requested=len(config.rules), rules_applied=sorted(applied),
                        rules_incompatible=sorted(incompatible),
                        public_contracts_checked=contracts,
                        files_with_baseline=len(tracked.intersection(current.files)))

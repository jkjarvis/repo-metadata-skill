#!/usr/bin/env python3
"""
check_repo_metrics.py — checks repo_metrics.json before it is sent.

  python3 check_repo_metrics.py repo_metrics.json

ERROR   = must be fixed (null/missing/extra key, wrong type, value not allowed,
          impossible numbers). Exit code 1 if any.
WARNING = looks suspicious; fix it or explain it in measurement_notes.
Python 3.8+, standard library only.
"""
import json
import re
import sys
from datetime import date

KEYS = ["repo_name", "description", "raw_loc", "logical_loc", "dependency_dirs_loc",
        "publicly_available_loc", "auto_generated_loc", "duplication_ratio", "is_fork",
        "total_source_files", "primary_language", "language_distribution",
        "non_merge_commit_count", "unique_contributors", "total_pr_count", "reviewed_pr_count",
        "ci_checks_on_prs", "deployment_infrastructure", "monitoring_observability",
        "test_suite_presence", "containerized", "visibility_history", "docstring_ratio",
        "readme_quality", "issue_tracker", "avg_function_length", "token_count",
        "measurement_notes", "first_commit_date", "last_commit_date", "active_months",
        "ticket_linked_commit_ratio"]
INTS = ["raw_loc", "logical_loc", "dependency_dirs_loc", "publicly_available_loc",
        "auto_generated_loc", "total_source_files", "non_merge_commit_count",
        "unique_contributors", "total_pr_count", "reviewed_pr_count", "token_count",
        "active_months"]
RATIOS = ["duplication_ratio", "docstring_ratio", "ticket_linked_commit_ratio"]
DATES = ["first_commit_date", "last_commit_date"]
ENUMS = {
    "ci_checks_on_prs": ["Yes", "No"],
    "deployment_infrastructure": ["None", "Basic CI", "Full CI-CD", "Enterprise"],
    "monitoring_observability": ["None", "Basic", "APM+Alerting", "Full SRE"],
    "test_suite_presence": ["None", "Basic", "Comprehensive"],
    "containerized": ["Yes", "No"],
    "visibility_history": ["Always Private", "Currently Private, Previously Public", "Public",
                           "Unknown"],
    "readme_quality": ["None", "Basic", "Detailed", "Comprehensive"],
    "issue_tracker": ["None", "Basic", "Linked to Commits", "Full+Design Docs"],
}
DEPLOY_ORDER = ENUMS["deployment_infrastructure"]


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def check_repo(r):
    errs, warns = [], []
    if not isinstance(r, dict):
        return ["entry is not a JSON object"], []
    keys = list(r.keys())
    missing = [k for k in KEYS if k not in r]
    extra = [k for k in keys if k not in KEYS]
    if missing:
        errs.append("missing keys: " + ", ".join(missing))
    if extra:
        errs.append("extra keys (not allowed): " + ", ".join(extra))
    if not missing and not extra and keys != KEYS:
        warns.append("keys are not in the required order")
    for k in KEYS:
        if k in r and (r[k] is None or r[k] == ""):
            errs.append("%s is %s; use the field's fallback value and add a note" %
                        (k, "null" if r[k] is None else "empty"))
    g = lambda k: r.get(k)

    if not isinstance(g("repo_name"), str) or "/" not in (g("repo_name") or ""):
        errs.append("repo_name must be 'owner/repo'")
    for k in INTS:
        v = g(k)
        if v is not None and (not is_num(v) or v < 0):
            errs.append("%s must be a number >= 0 (got %r)" % (k, v))
        elif is_num(v) and v != int(v):
            warns.append("%s should be a whole number (got %r)" % (k, v))
    for k in RATIOS:
        v = g(k)
        if v is not None and (not is_num(v) or not 0 <= v <= 1):
            errs.append("%s must be a decimal between 0.00 and 1.00 (got %r)" % (k, v))
    v = g("avg_function_length")
    if v is not None and (not is_num(v) or v < 0):
        errs.append("avg_function_length must be a number >= 0 (got %r)" % (v,))
    if g("is_fork") is not None and not isinstance(g("is_fork"), bool):
        errs.append("is_fork must be true or false (got %r)" % (g("is_fork"),))
    for k, allowed in ENUMS.items():
        v = g(k)
        if v is not None and v not in allowed:
            errs.append("%s must be one of %s (got %r)" % (k, allowed, v))
    parsed = {}
    for k in DATES:
        v = g(k)
        if v is None or v == "Unknown":
            continue
        if not isinstance(v, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            errs.append("%s must be 'YYYY-MM-DD' or 'Unknown' (got %r)" % (k, v))
            continue
        try:
            parsed[k] = date(int(v[:4]), int(v[5:7]), int(v[8:]))
        except ValueError:
            errs.append("%s is not a real date (%r)" % (k, v))
    if len(parsed) == 2:
        a, b = parsed["first_commit_date"], parsed["last_commit_date"]
        span = (b.year - a.year) * 12 + b.month - a.month + 1
        am = g("active_months")
        if a > b:
            errs.append("first_commit_date is after last_commit_date")
        elif is_num(am) and am > span:
            errs.append("active_months (%d) is more than the %d calendar months between the first "
                        "and last commit" % (am, span))
        if is_num(am) and am == 0:
            errs.append("active_months is 0 but commit dates are known")
    ld = g("language_distribution")
    if ld is not None:
        if not isinstance(ld, dict) or not all(is_num(x) for x in ld.values()):
            errs.append("language_distribution must be an object of language -> fraction")
        elif ld:
            total = sum(ld.values())
            if not 0.95 <= total <= 1.05:
                warns.append("language_distribution sums to %.2f, expected about 1.00" % total)
            top = max(ld, key=ld.get)
            if isinstance(g("primary_language"), str) and g("primary_language") != top:
                warns.append("primary_language is %r but the largest share in "
                             "language_distribution is %r" % (g("primary_language"), top))
    notes = g("measurement_notes")
    if notes is not None and (not isinstance(notes, list) or
                              not all(isinstance(n, str) for n in notes)):
        errs.append("measurement_notes must be an array of strings")
        notes = []
    notes = notes or []

    # Cross-field rules
    n = lambda k: g(k) if is_num(g(k)) else None
    if n("raw_loc") is not None and n("logical_loc") is not None:
        if n("raw_loc") < n("logical_loc"):
            errs.append("raw_loc (%d) is smaller than logical_loc (%d)" % (n("raw_loc"),
                                                                           n("logical_loc")))
        elif n("raw_loc") == n("logical_loc") and n("raw_loc") > 0:
            errs.append("raw_loc equals logical_loc; the prompt says this means a wrong measurement")
    for k in ("auto_generated_loc", "publicly_available_loc"):
        if n(k) is not None and n("logical_loc") is not None and n(k) > n("logical_loc"):
            errs.append("%s (%d) is larger than logical_loc (%d)" % (k, n(k), n("logical_loc")))
    if n("reviewed_pr_count") is not None and n("total_pr_count") is not None and \
            n("reviewed_pr_count") > n("total_pr_count"):
        errs.append("reviewed_pr_count is larger than total_pr_count")
    if g("visibility_history") in ("Public", "Currently Private, Previously Public") and \
            n("publicly_available_loc") is not None and n("logical_loc") is not None and \
            n("publicly_available_loc") != n("logical_loc"):
        errs.append("repo is or was public, so publicly_available_loc must equal logical_loc")
    if n("logical_loc") and not n("token_count"):
        warns.append("token_count is 0 although the repo has code")
    if n("logical_loc") and n("total_source_files") == 0:
        warns.append("total_source_files is 0 although the repo has code")
    if n("non_merge_commit_count") == 0 and (n("ticket_linked_commit_ratio") or 0) > 0:
        errs.append("ticket_linked_commit_ratio is above 0 but non_merge_commit_count is 0")
    tl = n("ticket_linked_commit_ratio")
    if tl is not None and g("issue_tracker") == "None" and tl >= 0.2:
        warns.append("issue_tracker is None but %.0f%% of commits reference a ticket" % (tl * 100))
    if tl == 0 and g("issue_tracker") in ("Linked to Commits", "Full+Design Docs") and \
            n("non_merge_commit_count"):
        warns.append("issue_tracker says commits are linked, but ticket_linked_commit_ratio is 0")
    if n("total_pr_count") == 0 and g("ci_checks_on_prs") == "Yes":
        errs.append("ci_checks_on_prs is Yes but total_pr_count is 0")
    if g("ci_checks_on_prs") == "Yes" and g("deployment_infrastructure") == "None":
        errs.append("ci_checks_on_prs is Yes, so deployment_infrastructure cannot be None "
                    "(a CI pipeline exists: at least 'Basic CI')")
    if g("containerized") == "No" and g("deployment_infrastructure") == "Enterprise":
        warns.append("deployment_infrastructure is Enterprise but containerized is No; check")
    if g("test_suite_presence") == "None" and g("deployment_infrastructure") in (
            "Full CI-CD", "Enterprise"):
        warns.append("Full CI-CD/Enterprise needs tests in the pipeline, but test_suite_presence "
                     "is None")
    for prefix, field in (("Q ", "ci_checks_on_prs"), ("R ", "deployment_infrastructure"),
                          ("S ", "monitoring_observability")):
        if not any(isinstance(x, str) and x.startswith(prefix + field) for x in notes):
            warns.append("measurement_notes has no '%s%s=...' evidence line (from "
                         "repo_evidence.py)" % (prefix, field))
    return errs, warns


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: python3 check_repo_metrics.py repo_metrics.json")
    try:
        with open(sys.argv[1], encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        print("ERROR  cannot read JSON: %s" % e)
        sys.exit(1)
    errors = warnings = 0
    if isinstance(doc, list):
        print("ERROR  top level must be an object with 'repos', not a bare array")
        doc = {"repos": doc}
        errors += 1
    for k, typ in (("organizations_scanned", list), ("total_repos_discovered", int),
                   ("skipped_repos", list), ("repos", list)):
        if not isinstance(doc.get(k), typ):
            print("ERROR  top-level '%s' missing or not a %s" % (k, typ.__name__))
            errors += 1
    repos = doc.get("repos") if isinstance(doc.get("repos"), list) else []
    seen = set()
    for i, r in enumerate(repos):
        name = r.get("repo_name", "#%d" % i) if isinstance(r, dict) else "#%d" % i
        if name in seen:
            print("ERROR  %s: listed twice" % name)
            errors += 1
        seen.add(name)
        errs, warns = check_repo(r)
        for e in errs:
            print("ERROR  %s: %s" % (name, e))
        for w in warns:
            print("WARN   %s: %s" % (name, w))
        errors += len(errs)
        warnings += len(warns)
    td = doc.get("total_repos_discovered")
    sk = doc.get("skipped_repos") if isinstance(doc.get("skipped_repos"), list) else []
    if isinstance(td, int) and td != len(repos) + len(sk):
        print("WARN   total_repos_discovered (%d) != analyzed (%d) + skipped (%d)" %
              (td, len(repos), len(sk)))
        warnings += 1
    print("\n%d repos checked: %d error(s), %d warning(s)" % (len(repos), errors, warnings))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()

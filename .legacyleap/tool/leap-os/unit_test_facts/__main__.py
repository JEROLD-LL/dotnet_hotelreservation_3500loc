"""unit_test_facts — deterministic helper for the canonical unit test suite.

Run from the project root (prefix: python3 -B .legacyleap/tool/leap-os/unit_test_facts):

  inventory                list the testable units found in the MCM and merge earlier classifications
  classify --input FILE    store the classifier's decisions (kind, testability, scope) in the inventory
  units --feature ID       print what is known about each unit of a feature (read-only; for the classifier)
  evidence --feature ID    write <ID>/evidence.json for the units that are in test scope
  scaffold-ctc / assign-ids / check-ctc / approve-ctc / apply-legacy-results
  legacy-prefix / build-legacy-ctc  the same for the legacy-first path (no MCM): id prefix, then ctc.json from the case-map
                           the canonical test cases of one feature
  scaffold-tbs / check-tbs / approve-tbs
                           the target binding of one feature
  seal-tests / freeze-check / check-results / gate
                           freeze what the implementer must not change, validate runner results, decide the gate
  review-pack --feature ID the human review pack (generated blocks only)
  status / parity          progress per feature, and the legacy-versus-modern report
  adapters                 list, validate and resolve adapter manifests
  usage [--start]          token usage and cost of a run, per agent and overall 

Options (every command): --root DIR, --mcm PATH, --features PATH, --specs-dir DIR, --config-dir DIR, --legacy-root DIR.
Every command prints one JSON object. Exit codes: 0 ok, 1 check failed or action needed (see error / errors), 2 error.
The MCM, features.json and the legacy code are only read. See README.md.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import adapters  # noqa: E402
import ctc  # noqa: E402
import freeze  # noqa: E402
import inventory  # noqa: E402
import legacy_ctc  # noqa: E402
import reports  # noqa: E402
import tbs  # noqa: E402
import usage  # noqa: E402
from facts_common import Ctx, ToolError, emit  # noqa: E402


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=".")
    common.add_argument("--mcm", default="scan_assessment_reports/meta_cognitive_model.json")
    common.add_argument("--features", default="scan_assessment_reports/features/features.json")
    common.add_argument("--specs-dir", default="scan_assessment_reports/canonical")
    common.add_argument("--config-dir", default=".legacyleap/config/leap-os")
    common.add_argument("--legacy-root", default=None)

    p = argparse.ArgumentParser(prog="unit_test_facts", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    def add(name, fn, *, feature=True, feature_required=True):
        sp = sub.add_parser(name, parents=[common])
        if feature:
            sp.add_argument("--feature", required=feature_required)
        sp.set_defaults(fn=fn)
        return sp

    add("status", reports.cmd_status, feature=False)
    add("inventory", inventory.cmd_inventory, feature=False)
    sp = add("classify", inventory.cmd_classify, feature=False)
    sp.add_argument("--input", required=True)
    sp = add("units", inventory.cmd_units, feature_required=False)
    sp.add_argument("--unclassified", action="store_true")
    sp.add_argument("--all", action="store_true")
    sp.add_argument("--part-id")
    sp.add_argument("--brief", action="store_true")
    add("evidence", inventory.cmd_evidence)
    sp = add("scaffold-ctc", ctc.cmd_scaffold_ctc)
    sp.add_argument("--force", action="store_true")
    add("assign-ids", ctc.cmd_assign_ids)
    add("check-ctc", ctc.cmd_check_ctc)
    sp = add("approve-ctc", ctc.cmd_approve_ctc)
    sp.add_argument("--by", required=True)
    sp.add_argument("--date")
    sp.add_argument("--reapprove", action="store_true")
    add("apply-legacy-results", ctc.cmd_apply_legacy_results)
    sp = add("legacy-prefix", legacy_ctc.cmd_legacy_prefix)
    sp.add_argument("--file", required=True)
    sp.add_argument("--unit")
    add("build-legacy-ctc", legacy_ctc.cmd_build_legacy_ctc)
    sp = add("scaffold-tbs", tbs.cmd_scaffold_tbs)
    sp.add_argument("--adapter", required=True)
    sp.add_argument("--force", action="store_true")
    add("check-tbs", tbs.cmd_check_tbs)
    sp = add("approve-tbs", tbs.cmd_approve_tbs)
    sp.add_argument("--by", required=True)
    sp.add_argument("--reapprove", action="store_true")
    sp = add("seal-tests", freeze.cmd_seal_tests)
    sp.add_argument("--side", required=True, choices=["legacy", "modern"])
    sp.add_argument("--path", action="append")
    sp.add_argument("--reseal", action="store_true")
    add("freeze-check", freeze.cmd_freeze_check)
    sp = add("check-results", freeze.cmd_check_results)
    sp.add_argument("--side", required=True, choices=["legacy", "modern"])
    sp = add("gate", freeze.cmd_gate)
    sp.add_argument("--attempt", type=int, default=None)
    sp.add_argument("--max-attempts", type=int, default=3)
    sp = add("usage", usage.cmd_usage, feature=False)
    sp.add_argument("--run", default="unit-test-legacy")
    sp.add_argument("--start", action="store_true")
    sp.add_argument("--since")
    sp.add_argument("--db")
    sp.add_argument("--session")
    add("review-pack", reports.cmd_review_pack)
    add("parity", reports.cmd_parity, feature=False)
    sp = add("adapters", adapters.cmd_adapters, feature=False)
    sp.add_argument("--check")
    sp.add_argument("--resolve", action="store_true")
    sp.add_argument("--role", choices=["source", "target"])
    return p


def run(argv=None):
    """Run one command and return (result object, exit code); nothing is printed."""
    args = build_parser().parse_args(argv)
    if args.command == "units" and not (args.feature or args.part_id):
        return {"ok": False, "error": "units needs --feature or --part-id"}, 2
    try:
        return args.fn(Ctx(args), args)
    except ToolError as exc:
        out = {"ok": False, "error": exc.message}
        out.update(exc.extra)
        return out, exc.code


def main():
    obj, code = run()
    emit(obj, code)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Regression tests for the evidence-ledger validator."""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path


SCRIPT_PATH = Path(__file__).with_name("validate_evidence_ledger.py")
SPEC = importlib.util.spec_from_file_location("validate_evidence_ledger", SCRIPT_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


VALID = {
    "run": {
        "query_date": "2026-09-14",
        "cnki_access": "cnki-live",
        "year_window": {"start": 2019, "end": 2023, "source": "skill-default", "conflicts": []},
        "search_log": [{"claim_id": "C1", "query": "国有企业 内部控制", "result_scope": "CNKI期刊结果前50条"}],
    },
    "claims": [{
        "claim_id": "C1", "target_sentence": "目标句。", "claim_type": "mechanism",
        "research_object": "国有企业", "management_issue": "内部控制",
        "mechanism": "风险识别", "boundary": "中国企业", "evidence_needed": "实证研究",
        "sources": [{
            "source_type": "journal", "title": "题名", "authors": "作者", "journal": "期刊",
            "year": 2023, "issue": "12(3)", "pages": "1-8", "cnki_record_id": "TEST",
            "query_date": "2026-09-14", "verification_status": "verified",
            "support_excerpt": "必要的短句", "support_location": "摘要", "proves": "能够证明目标机制",
            "support_level": "direct", "extrapolation_risk": "low", "decision": "adopted",
            "hard_gate_passed": True,
            "scores": {"direct_support": 35, "research_object": 16, "management_issue": 16,
                "boundary": 12, "total": 79},
            "core_status": {"label": "北大核心", "source": "期刊官方", "edition": "2023版"},
            "citation_count": {"value": 5, "source": "CNKI", "query_date": "2026-09-14", "verified": True},
            "publication_status": {"status": "current", "version": "final", "checked_at": "2026-09-14"},
        }],
    }],
}


def main() -> None:
    assert MODULE.validate(VALID)["ok"]
    paper = copy.deepcopy(VALID)
    claim = paper["claims"][0]
    for role in ("supporting", "core"):
        claim["claim_role"] = role
        assert MODULE.validate(paper, whole_paper=True)["ok"] == (role == "core")
    supporting = copy.deepcopy(claim)
    supporting.update(claim_id="C2", claim_role="supporting")
    paper["claims"].append(supporting)
    claim["sources"][0]["support_level"] = "context"
    assert not MODULE.validate(paper, whole_paper=True)["ok"]
    claim["sources"][0]["support_level"] = "mechanism"
    assert MODULE.validate(paper, whole_paper=True)["ok"]
    low_score = copy.deepcopy(VALID)
    source = low_score["claims"][0]["sources"][0]
    source["scores"].update(direct_support=29, research_object=20, management_issue=20, boundary=15, total=84)
    source["citation_count"]["value"] = 10000
    source["download_count"] = {**source["citation_count"], "value": 50000}
    assert not MODULE.validate(low_score)["ok"]

    for year in (2018, 2019, 2023, 2024, 2025, 2026):
        ledger = copy.deepcopy(VALID)
        ledger["claims"][0]["sources"][0]["year"] = year
        assert MODULE.validate(ledger)["ok"] == (2019 <= year <= 2023)

    other_window = copy.deepcopy(VALID)
    other_window["run"]["year_window"].update(start=2024, end=2026)
    other_window["claims"][0]["sources"][0]["year"] = 2025
    assert not MODULE.validate(other_window)["ok"]
    other_window["run"]["year_window"]["source"] = "user-request"
    assert MODULE.validate(other_window)["ok"]

    missing_metrics = copy.deepcopy(VALID)
    source = missing_metrics["claims"][0]["sources"][0]
    del source["citation_count"]
    assert MODULE.validate(missing_metrics)["ok"]
    source["citation_count"] = {"value": None, "note": "页面未显示"}
    assert MODULE.validate(missing_metrics)["ok"]
    source["download_count"] = {"value": -1, "source": "CNKI", "query_date": "2026-09-14", "verified": True}
    assert not MODULE.validate(missing_metrics)["ok"]
    unverified = copy.deepcopy(VALID)
    unverified["claims"][0]["sources"][0]["verification_status"] = "unverified"
    assert not MODULE.validate(unverified)["ok"]
    retracted = copy.deepcopy(VALID)
    retracted["claims"][0]["sources"][0]["publication_status"]["status"] = "retracted"
    assert not MODULE.validate(retracted)["ok"]
    print("Evidence-ledger regression tests passed")


if __name__ == "__main__":
    main()

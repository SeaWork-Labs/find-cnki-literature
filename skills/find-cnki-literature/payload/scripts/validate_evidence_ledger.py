#!/usr/bin/env python3
"""Validate the auditable evidence ledger required by find-cnki-literature."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path


SCORE_LIMITS = {
    "direct_support": 45,
    "research_object": 20,
    "management_issue": 20,
    "boundary": 15,
}
SUPPORT_LEVELS = {"direct", "mechanism", "context", "boundary"}
RISKS = {"none", "low", "medium", "high"}
DECISIONS = {"adopted", "backup", "rejected"}


def present(value) -> bool:
    return value is not None and (not isinstance(value, str) or bool(value.strip()))


def require_fields(obj: dict, fields: tuple[str, ...], path: str, errors: list[str]) -> None:
    for field in fields:
        if field not in obj or not present(obj[field]):
            errors.append(f"{path}.{field} 缺失")


def valid_iso_date(value) -> bool:
    try:
        date.fromisoformat(value)
        return True
    except (TypeError, ValueError):
        return False


def validate_scores(source: dict, path: str, errors: list[str]) -> None:
    scores = source.get("scores")
    if not isinstance(scores, dict):
        errors.append(f"{path}.scores 缺失")
        return
    total = 0
    for field, maximum in SCORE_LIMITS.items():
        value = scores.get(field)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= maximum:
            errors.append(f"{path}.scores.{field} 必须在0—{maximum}之间")
        else:
            total += value
    declared = scores.get("total")
    if not isinstance(declared, (int, float)) or declared != total:
        errors.append(f"{path}.scores.total 必须等于四项分数之和{total}")
    if source.get("decision") == "adopted":
        if total < 75:
            errors.append(f"{path} 采用文献总分不得低于75")
        direct_support = scores.get("direct_support")
        if not isinstance(direct_support, (int, float)) or direct_support < 30:
            errors.append(f"{path} 采用文献直接支持分不得低于30")


def validate_journal(source: dict, path: str, year_start: int, year_end: int, errors: list[str]) -> None:
    require_fields(source, (
        "title", "authors", "journal", "year", "issue", "pages", "query_date",
        "verification_status", "support_excerpt", "support_location", "proves",
        "support_level", "extrapolation_risk", "decision", "hard_gate_passed",
    ), path, errors)
    if not present(source.get("cnki_url")) and not present(source.get("cnki_record_id")):
        errors.append(f"{path} 缺少cnki_url或cnki_record_id")
    if source.get("support_level") not in SUPPORT_LEVELS:
        errors.append(f"{path}.support_level 非法")
    if source.get("extrapolation_risk") not in RISKS:
        errors.append(f"{path}.extrapolation_risk 非法")
    if source.get("decision") not in DECISIONS:
        errors.append(f"{path}.decision 非法")
    if source.get("hard_gate_passed") is True:
        validate_scores(source, path, errors)
    elif not present(source.get("rejection_reason")):
        errors.append(f"{path} 未通过硬门槛时必须填写rejection_reason")
    if source.get("decision") == "adopted":
        if source.get("hard_gate_passed") is not True:
            errors.append(f"{path} 采用文献必须通过硬门槛")
        if source.get("verification_status") != "verified":
            errors.append(f"{path} 采用文献必须完成题录与CNKI可检索性核验")
        if source.get("extrapolation_risk") == "high":
            errors.append(f"{path} 高外推风险文献不得采用")
        year = source.get("year")
        if not isinstance(year, int) or not year_start <= year <= year_end:
            errors.append(f"{path}.year 不在已解析年份窗口{year_start}—{year_end}")
    if not valid_iso_date(source.get("query_date")):
        errors.append(f"{path}.query_date 必须为YYYY-MM-DD")

    core = source.get("core_status")
    if not isinstance(core, dict):
        errors.append(f"{path}.core_status 缺失")
    else:
        require_fields(core, ("label", "source"), f"{path}.core_status", errors)
        if core.get("label") not in {None, "none", "未标识"} and "edition" not in core:
            errors.append(f"{path}.core_status.edition 缺失")

    for field in ("citation_count", "download_count"):
        if field not in source:
            continue
        metric = source[field]
        metric_path = f"{path}.{field}"
        if not isinstance(metric, dict):
            errors.append(f"{metric_path} 必须为对象")
            continue
        value = metric.get("value")
        if value is None:
            require_fields(metric, ("note",), metric_path, errors)
            continue
        require_fields(metric, ("source", "query_date", "verified"), metric_path, errors)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            errors.append(f"{metric_path}.value 必须为非负整数或null")
        if not valid_iso_date(metric.get("query_date")):
            errors.append(f"{metric_path}.query_date 必须为YYYY-MM-DD")

    publication = source.get("publication_status")
    if not isinstance(publication, dict):
        errors.append(f"{path}.publication_status 缺失")
    else:
        require_fields(publication, ("status", "version", "checked_at"), f"{path}.publication_status", errors)
        if source.get("decision") == "adopted" and publication.get("status") in {"retracted", "unknown", None}:
            errors.append(f"{path} 撤稿或状态不明的文献不得采用")
        if publication.get("status") == "corrected" and not present(publication.get("correction_note")):
            errors.append(f"{path}.publication_status 缺少勘误说明")


def validate_official(source: dict, path: str, errors: list[str]) -> None:
    require_fields(source, (
        "title", "issuing_authority", "publication_date", "official_url",
        "effective_status", "checked_at", "proves", "decision",
    ), path, errors)
    if source.get("decision") == "adopted" and source.get("effective_status") in {"repealed", "unknown", None}:
        errors.append(f"{path} 已废止或效力不明的一手来源不得采用")


def validate(data: dict, whole_paper: bool = False) -> dict:
    errors = []
    run = data.get("run")
    if not isinstance(run, dict):
        return {"ok": False, "errors": ["run 缺失"]}
    require_fields(run, ("query_date", "cnki_access", "year_window", "search_log"), "run", errors)
    if not valid_iso_date(run.get("query_date")):
        errors.append("run.query_date 必须为YYYY-MM-DD")
    window = run.get("year_window") if isinstance(run.get("year_window"), dict) else {}
    require_fields(window, ("start", "end", "source", "conflicts"), "run.year_window", errors)
    start, end = window.get("start"), window.get("end")
    if not isinstance(start, int) or not isinstance(end, int) or start > end:
        errors.append("run.year_window.start/end 非法")
        start, end = 0, 9999
    if window.get("source") == "skill-default" and (start, end) != (2019, 2023):
        errors.append("run.year_window 技能默认窗口必须为2019—2023")
    if not isinstance(window.get("conflicts"), list):
        errors.append("run.year_window.conflicts 必须为数组")
    if not isinstance(run.get("search_log"), list) or not run.get("search_log"):
        errors.append("run.search_log 至少记录一条检索式及结果范围")
    else:
        for index, item in enumerate(run["search_log"]):
            if not isinstance(item, dict):
                errors.append(f"run.search_log[{index}] 非对象")
                continue
            require_fields(item, ("claim_id", "query", "result_scope"), f"run.search_log[{index}]", errors)

    claims = data.get("claims")
    if not isinstance(claims, list) or not claims:
        errors.append("claims 至少包含一个证据槽位")
        claims = []
    seen_claims = set()
    adopted_count = 0
    core_count = 0
    for claim_index, claim in enumerate(claims):
        path = f"claims[{claim_index}]"
        if not isinstance(claim, dict):
            errors.append(f"{path} 非对象")
            continue
        require_fields(claim, (
            "claim_id", "target_sentence", "claim_type", "research_object",
            "management_issue", "mechanism", "boundary", "evidence_needed", "sources",
        ), path, errors)
        claim_id = claim.get("claim_id")
        if claim_id in seen_claims:
            errors.append(f"{path}.claim_id 重复")
        seen_claims.add(claim_id)
        sources = claim.get("sources")
        if not isinstance(sources, list) or not sources:
            errors.append(f"{path}.sources 至少包含一个候选来源或证据缺口记录")
            continue
        if whole_paper:
            role = claim.get("claim_role")
            if role == "core":
                core_count += 1
                covered = any(
                    isinstance(item, dict) and item.get("source_type") == "journal"
                    and item.get("decision") == "adopted"
                    and item.get("support_level") in ("direct", "mechanism")
                    for item in sources
                )
                if not covered:
                    errors.append(f"{path} 核心论点 {claim_id} 缺少匹配的期刊证据")
            elif role != "supporting":
                errors.append(f"{path}.claim_role 须为 core 或 supporting")
        for source_index, source in enumerate(sources):
            source_path = f"{path}.sources[{source_index}]"
            if not isinstance(source, dict):
                errors.append(f"{source_path} 非对象")
                continue
            source_type = source.get("source_type")
            if source_type == "journal":
                validate_journal(source, source_path, start, end, errors)
            elif source_type == "official":
                validate_official(source, source_path, errors)
            elif source_type == "evidence_gap":
                require_fields(source, ("reason", "next_action"), source_path, errors)
            else:
                errors.append(f"{source_path}.source_type 非法")
            if source.get("decision") == "adopted":
                adopted_count += 1
    if whole_paper and not core_count:
        errors.append("整篇复核须登记需要期刊支持的核心专业论点")
    return {"ok": not errors, "claim_count": len(claims), "adopted_source_count": adopted_count, "errors": errors}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--compact", action="store_true")
    parser.add_argument("--whole-paper", action="store_true", help="检查整组文献对核心专业论点的覆盖")
    args = parser.parse_args()
    try:
        data = json.loads(args.ledger.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"无法读取证据清单：{exc}", file=sys.stderr)
        return 2
    result = validate(data, whole_paper=args.whole_paper)
    print(json.dumps(result, ensure_ascii=False, indent=None if args.compact else 2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

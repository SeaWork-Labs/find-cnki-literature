#!/usr/bin/env python3
"""Audit numbered body citations and reference entries in a DOCX file."""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SIMPLE_CITATION = re.compile(r"\[(\d+)\]")
FULLWIDTH_CITATION = re.compile(r"［([0-9０-９]+)］")
COMBINED_CITATION = re.compile(r"\[(?:\d+\s*[,，、;；/／\-–—]\s*)+\d+\]")
ADJACENT_CITATION = re.compile(r"\[\d+\]\s*\[\d+\]")
REFERENCE_ENTRY = re.compile(r"^\s*\[(\d+)\]\s*(.+)")
FULLWIDTH_REFERENCE_ENTRY = re.compile(r"^\s*［([0-9０-９]+)］")
JOURNAL_TYPE = re.compile(r"\[J\]", re.IGNORECASE)
DOI_FIELD = re.compile(r"\bDOI\s*[:：]\s*\S+", re.IGNORECASE)
URL_FIELD = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
CNKI_FIELD = re.compile(r"\bCNKI\s*[:：]\s*\S+", re.IGNORECASE)
JOURNAL_TAIL = re.compile(
    r"^[.．。]\s*.+?[,，]\s*(?:19|20)\d{2}"
    r"(?:\s*[,，]\s*\d+)?\s*\([^()]+\)\s*[:：]\s*"
    r"[A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?"
    r"(?:\s*[,，+]\s*[A-Za-z]?\d+(?:\s*[-–—]\s*[A-Za-z]?\d+)?)*"
    r"\s*[.．。]\s*$"
)
CHAPTER_HEADING = re.compile(
    r"^\s*(?:第[一二三四五六七八九十百\d]+章|[一二三四五六七八九十百]+[、.．])\s*(.+)?$"
)
SUBSECTION_HEADING = re.compile(
    r"^\s*(?:\d+\.\d+(?:\.\d+)?|（[一二三四五六七八九十]+）|\([一二三四五六七八九十]+\))\s*(.+)?$"
)
ENDING_HEADINGS = {"结束语", "结语", "结论", "总结", "总结与展望", "结论与展望"}
HIDDEN_CHANGE_TAGS = {f"{W}del", f"{W}moveFrom"}


def run_text(run: ET.Element) -> str:
    return "".join(node.text or "" for node in run.iter(f"{W}t"))


def visible_runs(node: ET.Element):
    """Yield runs visible in the final document view, excluding deletions/move-from."""
    for child in node:
        if child.tag in HIDDEN_CHANGE_TAGS:
            continue
        if child.tag == f"{W}r":
            yield child
        else:
            yield from visible_runs(child)


def paragraph_text(paragraph: ET.Element) -> str:
    return "".join(run_text(run) for run in visible_runs(paragraph))


class StyleResolver:
    """Resolve direct, character-style, paragraph-style and default vertAlign."""

    def __init__(self, styles_root: ET.Element | None):
        self.default = "baseline"
        self.styles: dict[str, tuple[str | None, str | None]] = {}
        self.cache: dict[str, str] = {}
        if styles_root is None:
            return
        default_vert = styles_root.find(
            f"{W}docDefaults/{W}rPrDefault/{W}rPr/{W}vertAlign"
        )
        if default_vert is not None:
            self.default = default_vert.get(f"{W}val", "baseline")
        for style in styles_root.findall(f"{W}style"):
            style_id = style.get(f"{W}styleId")
            if not style_id:
                continue
            based_on = style.find(f"{W}basedOn")
            vert = style.find(f"{W}rPr/{W}vertAlign")
            self.styles[style_id] = (
                based_on.get(f"{W}val") if based_on is not None else None,
                vert.get(f"{W}val") if vert is not None else None,
            )

    def style_alignment(self, style_id: str | None, trail: set[str] | None = None) -> str:
        if not style_id:
            return self.default
        if style_id in self.cache:
            return self.cache[style_id]
        trail = set() if trail is None else set(trail)
        if style_id in trail:
            return self.default
        trail.add(style_id)
        based_on, alignment = self.styles.get(style_id, (None, None))
        resolved = alignment or self.style_alignment(based_on, trail)
        self.cache[style_id] = resolved
        return resolved

    def run_alignment(self, run: ET.Element, paragraph: ET.Element) -> str:
        direct = run.find(f"{W}rPr/{W}vertAlign")
        if direct is not None:
            return direct.get(f"{W}val", "baseline")
        run_style = run.find(f"{W}rPr/{W}rStyle")
        if run_style is not None:
            return self.style_alignment(run_style.get(f"{W}val"))
        paragraph_style = paragraph.find(f"{W}pPr/{W}pStyle")
        if paragraph_style is not None:
            return self.style_alignment(paragraph_style.get(f"{W}val"))
        return self.default


def citation_runs(paragraph: ET.Element, styles: StyleResolver):
    for run in visible_runs(paragraph):
        text = run_text(run)
        if SIMPLE_CITATION.search(text):
            is_superscript = styles.run_alignment(run, paragraph) == "superscript"
            for number in SIMPLE_CITATION.findall(text):
                yield int(number), is_superscript, text


def citation_format_leaks(paragraph, paragraph_index, styles) -> list[dict]:
    issues = []
    runs = list(visible_runs(paragraph))
    for run_index, run in enumerate(runs):
        text = run_text(run)
        matches = list(SIMPLE_CITATION.finditer(text))
        if not matches:
            continue
        alignment = styles.run_alignment(run, paragraph)
        if alignment == "superscript":
            non_citation_text = SIMPLE_CITATION.sub("", text)
            if non_citation_text.strip():
                issues.append({"paragraph": paragraph_index, "run": run_index,
                    "type": "citation_run_contains_non_citation_text",
                    "alignment": alignment, "run_text": text,
                    "affected_text": non_citation_text})
        if text[matches[-1].end():].strip():
            continue
        for next_run_index in range(run_index + 1, len(runs)):
            following_text = run_text(runs[next_run_index])
            if not following_text:
                continue
            following_alignment = styles.run_alignment(runs[next_run_index], paragraph)
            if following_alignment in {"superscript", "subscript"}:
                issues.append({"paragraph": paragraph_index, "run": next_run_index,
                    "type": "following_text_not_baseline",
                    "alignment": following_alignment, "run_text": following_text})
            break
    return issues


def forbidden_reference_metadata(text, paragraph_index, number) -> list[dict]:
    if not JOURNAL_TYPE.search(text):
        return []
    issues = []
    for issue_type, pattern in (("doi", DOI_FIELD), ("url", URL_FIELD), ("cnki_record", CNKI_FIELD)):
        for match in pattern.finditer(text):
            issues.append({"paragraph": paragraph_index, "number": number,
                "type": issue_type, "text": match.group(0)})
    return issues


def journal_reference_problems(text, paragraph_index, number) -> list[dict]:
    if not JOURNAL_TYPE.search(text):
        return []
    problems = []
    prefix, suffix = JOURNAL_TYPE.split(text, maxsplit=1)
    if not re.match(r"^\s*[^.．。]+[.．。]\s*[^.．。]+$", prefix):
        problems.append("作者与题名字段不完整")
    if not JOURNAL_TAIL.match(suffix):
        problems.append("期刊、年份、卷期、页码或结尾句点格式不完整")
    return [{"paragraph": paragraph_index, "number": number,
        "problems": problems, "text": text}] if problems else []


def normalized_reference_fingerprint(text: str) -> str:
    return re.sub(r"[\s.．。,，:：;；]", "", text).casefold()


def load_document(docx_path: Path) -> tuple[list[ET.Element], StyleResolver]:
    with zipfile.ZipFile(docx_path) as archive:
        document_root = ET.fromstring(archive.read("word/document.xml"))
        try:
            styles_root = ET.fromstring(archive.read("word/styles.xml"))
        except KeyError:
            styles_root = None
    return list(document_root.iter(f"{W}p")), StyleResolver(styles_root)


def normalized_heading(text: str) -> str:
    return re.sub(r"[\s：:、.．]+", "", text)


def is_ending_heading(text: str) -> bool:
    normalized = normalized_heading(text)
    if normalized in ENDING_HEADINGS:
        return True
    match = CHAPTER_HEADING.match(text)
    return bool(match and normalized_heading(match.group(1) or "") in ENDING_HEADINGS)


def build_distribution(paragraphs, texts, body_end, styles):
    chapters, outside_scope, seen_numbers = [], [], set()
    current_chapter = current_subsection = None
    ending_started = False
    for index, paragraph in enumerate(paragraphs[:body_end]):
        text = texts[index].strip()
        chapter_match = CHAPTER_HEADING.match(text)
        if chapter_match:
            if is_ending_heading(text):
                ending_started, current_chapter, current_subsection = True, None, None
            elif not ending_started:
                current_chapter = {"heading": text, "paragraph": index,
                    "first_citation_numbers": [], "citation_occurrences": [], "subsections": []}
                chapters.append(current_chapter)
                current_subsection = None
            continue
        if is_ending_heading(text):
            ending_started, current_chapter, current_subsection = True, None, None
            continue
        if SUBSECTION_HEADING.match(text) and current_chapter is not None and not ending_started:
            current_subsection = {"heading": text, "paragraph": index,
                "first_citation_numbers": [], "citation_occurrences": []}
            current_chapter["subsections"].append(current_subsection)
            continue
        numbers = [number for number, _, _ in citation_runs(paragraph, styles)]
        if not numbers:
            continue
        if current_chapter is None or ending_started:
            outside_scope.append({"paragraph": index, "numbers": numbers, "text": text})
            seen_numbers.update(numbers)
            continue
        current_chapter["citation_occurrences"].extend(numbers)
        if current_subsection is not None:
            current_subsection["citation_occurrences"].extend(numbers)
        for number in numbers:
            if number in seen_numbers:
                continue
            seen_numbers.add(number)
            current_chapter["first_citation_numbers"].append(number)
            if current_subsection is not None:
                current_subsection["first_citation_numbers"].append(number)

    all_first = [n for c in chapters for n in c["first_citation_numbers"]]
    cited_chapters = [c for c in chapters if c["first_citation_numbers"]]
    subsection_counts = [(c["heading"], s["heading"], len(s["first_citation_numbers"]))
        for c in chapters for s in c["subsections"] if s["first_citation_numbers"]]
    warnings = []
    if len(chapters) > 1 and len(all_first) >= len(chapters) and len(cited_chapters) < len(chapters):
        missing = [c["heading"] for c in chapters if not c["first_citation_numbers"]]
        warnings.append("不同文献数量足以覆盖正文各章，但以下章节没有不同文献首次引用：" + "；".join(missing))
    if len(all_first) >= 4 and subsection_counts:
        chapter, subsection, max_count = max(subsection_counts, key=lambda item: item[2])
        ratio = max_count / len(all_first)
        if ratio > 0.6:
            warnings.append(f"不同文献首次引用过度集中：{chapter} / {subsection}包含{max_count}/{len(all_first)}篇（{ratio:.0%}）")
    return {"scope": "第一章至结束语、结语或结论之前；摘要、引言和结束部分不计入",
        "chapters": chapters, "outside_scope_citations": outside_scope}, warnings


def audit(docx_path: Path, allow_empty: bool = False) -> dict:
    paragraphs, styles = load_document(docx_path)
    texts = [paragraph_text(p) for p in paragraphs]
    reference_start = next((i for i, text in enumerate(texts)
        if re.sub(r"\s+", "", text) in {"参考文献", "主要参考文献"}), None)
    body_end = len(paragraphs) if reference_start is None else reference_start
    reference_paragraphs = [] if reference_start is None else paragraphs[reference_start + 1:]

    body_occurrences, non_superscript, format_leaks = [], [], []
    combined, adjacent, fullwidth_citations, invalid_citation_labels = [], [], [], []
    for index, paragraph in enumerate(paragraphs[:body_end]):
        text = texts[index]
        combined += [{"paragraph": index, "text": m.group(0)} for m in COMBINED_CITATION.finditer(text)]
        adjacent += [{"paragraph": index, "text": m.group(0)} for m in ADJACENT_CITATION.finditer(text)]
        fullwidth_citations += [{"paragraph": index, "text": m.group(0)} for m in FULLWIDTH_CITATION.finditer(text)]
        invalid_citation_labels += [{"paragraph": index, "text": m.group(0)}
            for m in SIMPLE_CITATION.finditer(text) if m.group(1).startswith("0")]
        for number, is_superscript, citation_run_text in citation_runs(paragraph, styles):
            body_occurrences.append(number)
            if not is_superscript:
                non_superscript.append({"paragraph": index, "number": number, "run_text": citation_run_text})
        format_leaks.extend(citation_format_leaks(paragraph, index, styles))

    references, reference_numbers = {}, []
    duplicate_numbers, duplicate_entries = [], []
    invalid_reference_labels, fullwidth_reference_labels = [], []
    superscript_references, forbidden_fields, malformed_journals = [], [], []
    fingerprints = {}
    start = (reference_start + 1) if reference_start is not None else 0
    for offset, paragraph in enumerate(reference_paragraphs, start=start):
        text = paragraph_text(paragraph)
        fullwidth_match = FULLWIDTH_REFERENCE_ENTRY.match(text)
        if fullwidth_match:
            fullwidth_reference_labels.append({"paragraph": offset, "text": fullwidth_match.group(0)})
            continue
        match = REFERENCE_ENTRY.match(text)
        if not match:
            continue
        raw_number, entry_text = match.group(1), match.group(2).strip()
        number = int(raw_number)
        reference_numbers.append(number)
        if raw_number.startswith("0") or number == 0:
            invalid_reference_labels.append({"paragraph": offset, "text": match.group(0)})
        if number in references:
            duplicate_numbers.append({"paragraph": offset, "number": number})
        else:
            references[number] = entry_text
        fingerprint = normalized_reference_fingerprint(entry_text)
        if fingerprint in fingerprints:
            duplicate_entries.append({"paragraph": offset, "number": number,
                "duplicates_number": fingerprints[fingerprint]})
        else:
            fingerprints[fingerprint] = number
        forbidden_fields.extend(forbidden_reference_metadata(entry_text, offset, number))
        malformed_journals.extend(journal_reference_problems(entry_text, offset, number))
        for run_number, is_superscript, citation_run_text in citation_runs(paragraph, styles):
            if run_number == number and is_superscript:
                superscript_references.append({"paragraph": offset, "number": number,
                    "run_text": citation_run_text})

    first_occurrence = []
    for number in body_occurrences:
        if number not in first_occurrence:
            first_occurrence.append(number)
    expected = list(range(1, len(first_occurrence) + 1))
    body_set, reference_set = set(body_occurrences), set(references)
    distribution, distribution_warnings = build_distribution(paragraphs, texts, body_end, styles)

    errors = []
    if reference_start is None: errors.append("未找到“参考文献”标题")
    if not allow_empty and not body_occurrences: errors.append("正文未识别到任何半角方括号编号引文")
    if not allow_empty and not reference_numbers: errors.append("参考文献表未识别到任何半角方括号编号题录")
    if first_occurrence != expected: errors.append(f"正文首次出现顺序不连续：实际{first_occurrence}，期望{expected}")
    if reference_numbers != expected: errors.append(f"文末题录排列或编号不连续：实际{reference_numbers}，期望{expected}")
    if combined: errors.append("正文存在组合或区间编号")
    if adjacent: errors.append("正文同一处存在相邻并列编号")
    if fullwidth_citations or fullwidth_reference_labels: errors.append("正文或文末使用了全角方括号编号，必须统一为半角[n]")
    if invalid_citation_labels or invalid_reference_labels: errors.append("正文或文末存在0号、前导零等非法编号")
    if duplicate_numbers: errors.append("文末参考文献存在重复编号")
    if duplicate_entries: errors.append("文末参考文献存在重复题录")
    if non_superscript: errors.append("正文存在未设置为上角标的引用序号")
    if format_leaks: errors.append("正文引用上角标格式泄漏到标点或后续文字，或引用后文字被设为下标")
    if superscript_references: errors.append("文末参考文献编号不应设置为上角标")
    if forbidden_fields: errors.append("期刊题录含DOI、网址或CNKI记录字段；期刊文献应以页码和句点结束")
    if malformed_journals: errors.append("期刊题录缺少作者、题名、期刊、年份、卷期、页码或结尾句点")
    if body_set - reference_set: errors.append(f"正文序号缺少文末题录：{sorted(body_set - reference_set)}")
    if reference_set - body_set: errors.append(f"文末题录未在正文引用：{sorted(reference_set - body_set)}")

    return {"file": str(docx_path), "ok": not errors, "allow_empty": allow_empty,
        "reference_heading_found": reference_start is not None,
        "body_occurrences": body_occurrences, "first_occurrence_order": first_occurrence,
        "reference_numbers": reference_numbers, "reference_number_set": sorted(reference_set),
        "combined_citations": combined, "adjacent_citations": adjacent,
        "fullwidth_citations": fullwidth_citations, "invalid_citation_labels": invalid_citation_labels,
        "non_superscript_body_citations": non_superscript,
        "citation_format_leaks": format_leaks,
        "duplicate_reference_numbers": duplicate_numbers,
        "duplicate_reference_entries": duplicate_entries,
        "fullwidth_reference_labels": fullwidth_reference_labels,
        "invalid_reference_labels": invalid_reference_labels,
        "malformed_journal_references": malformed_journals,
        "superscript_reference_entries": superscript_references,
        "forbidden_reference_fields": forbidden_fields,
        "citation_distribution": distribution, "distribution_warnings": distribution_warnings,
        "errors": errors}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("docx", type=Path)
    parser.add_argument("--compact", action="store_true")
    parser.add_argument("--allow-empty", action="store_true",
        help="仅用于诊断本来就不应含引文的文档；技能交付不得使用")
    args = parser.parse_args()
    if not args.docx.is_file():
        print(f"文件不存在：{args.docx}", file=sys.stderr)
        return 2
    try:
        result = audit(args.docx, allow_empty=args.allow_empty)
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        print(f"无法读取DOCX：{exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=None if args.compact else 2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

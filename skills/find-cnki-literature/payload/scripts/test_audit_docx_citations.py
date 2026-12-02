#!/usr/bin/env python3
"""Regression tests for DOCX citation and bibliography auditing."""

from __future__ import annotations

import importlib.util
import tempfile
import zipfile
from pathlib import Path


SCRIPT_PATH = Path(__file__).with_name("audit_docx_citations.py")
SPEC = importlib.util.spec_from_file_location("audit_docx_citations", SCRIPT_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


def run_xml(text: str, alignment: str | None = None, style: str | None = None) -> str:
    props = []
    if style:
        props.append(f'<w:rStyle w:val="{style}"/>')
    if alignment:
        props.append(f'<w:vertAlign w:val="{alignment}"/>')
    prop_xml = f'<w:rPr>{"".join(props)}</w:rPr>' if props else ""
    return f"<w:r>{prop_xml}<w:t>{text}</w:t></w:r>"


def make_docx(
    body_runs: str,
    path: Path,
    references: list[str] | None = None,
    styles_xml: str | None = None,
) -> None:
    if references is None:
        references = ["[1] 作者.测试文献[J].测试期刊,2024(01):1-2."]
    reference_xml = "".join(f"<w:p>{run_xml(text)}</w:p>" for text in references)
    document_xml = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p>{run_xml("一、测试章节")}</w:p>
    <w:p>{run_xml("正文")}{body_runs}</w:p>
    <w:p>{run_xml("参考文献")}</w:p>
    {reference_xml}
  </w:body>
</w:document>'''
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", document_xml)
        if styles_xml:
            archive.writestr("word/styles.xml", styles_xml)


def result_for(body_runs: str, references=None, styles_xml=None, allow_empty=False):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "case.docx"
        make_docx(body_runs, path, references, styles_xml)
        return MODULE.audit(path, allow_empty=allow_empty)


def assert_ok(body_runs: str, references=None, styles_xml=None, allow_empty=False):
    result = result_for(body_runs, references, styles_xml, allow_empty)
    assert result["ok"], result


def assert_bad(body_runs: str, references=None, styles_xml=None):
    result = result_for(body_runs, references, styles_xml)
    assert not result["ok"], result


def main() -> None:
    valid_ref = "[1] 作者.题名[J].期刊,2024(01):1-8."
    ref2 = "[2] 乙作者.乙题名[J].乙期刊,2024,12(02):9-18."

    assert_ok(run_xml("[1]", "superscript") + run_xml("。"), [valid_ref])
    assert_ok(run_xml("[1]", "superscript") + run_xml("。"), ["[1] 作者.题名[J].期刊,2024(01):16-20+31."])
    assert_bad(run_xml("[1]。", "superscript"), [valid_ref])
    assert_bad(run_xml("[1]", "superscript") + run_xml("。", "superscript"), [valid_ref])
    assert_bad(run_xml("[1]", "superscript") + run_xml("。", "subscript"), [valid_ref])

    assert_bad(run_xml("[1][2]", "superscript") + run_xml("。"), [valid_ref, ref2])
    assert_bad(run_xml("[1；2]", "superscript") + run_xml("。"), [valid_ref, ref2])
    assert_bad(run_xml("［1］", "superscript") + run_xml("。"), ["［1］ 作者.题名[J].期刊,2024(01):1-8."])
    assert_bad(run_xml("[01]", "superscript") + run_xml("。"), ["[01] 作者.题名[J].期刊,2024(01):1-8."])

    body12 = run_xml("[1]", "superscript") + run_xml("甲") + run_xml("[2]", "superscript") + run_xml("。")
    assert_bad(body12, [ref2, valid_ref])
    assert_bad(run_xml("[1]", "superscript") + run_xml("。"), [valid_ref, "[1] 乙作者.乙题名[J].乙期刊,2024(02):9-18."])
    assert_bad(body12, [valid_ref, "[2] 作者.题名[J].期刊,2024(01):1-8."])
    assert_bad(run_xml("[1]", "superscript") + run_xml("。"), ["[1] 任意内容[J]."])
    assert_bad(run_xml("[1]", "superscript") + run_xml("。"), [valid_ref + "DOI:10.1234/example"])
    assert_bad(run_xml("[1]", "superscript") + run_xml("。"), [valid_ref + "https://example.com"])
    assert_bad(run_xml("[1]", "superscript") + run_xml("。"), [valid_ref + "CNKI:SUN:TEST"])

    assert_bad(run_xml("无引文。"), [])
    assert_ok(run_xml("无引文。"), [], allow_empty=True)

    styles_xml = '''<?xml version="1.0" encoding="UTF-8"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:style w:type="character" w:styleId="Citation"><w:rPr><w:vertAlign w:val="superscript"/></w:rPr></w:style>
</w:styles>'''
    assert_ok(run_xml("[1]", style="Citation") + run_xml("。"), [valid_ref], styles_xml)
    assert_bad(run_xml("[1]", "superscript") + run_xml("。", style="Citation"), [valid_ref], styles_xml)

    visible_with_deleted = run_xml("[1]", "superscript") + '<w:del><w:r><w:t>[2]</w:t></w:r></w:del>' + run_xml("。")
    assert_ok(visible_with_deleted, [valid_ref])

    print("21 DOCX citation regression tests passed")


if __name__ == "__main__":
    main()

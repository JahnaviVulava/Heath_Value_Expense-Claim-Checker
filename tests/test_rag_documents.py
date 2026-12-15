import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.rag.documents import PolicySection, chunk_policy_sections, extract_policy_document


def test_txt_extraction_preserves_heading_and_normalizes_text(tmp_path):
    path = tmp_path / "policy.txt"
    path.write_text("# Meals\n\nMeal allowance is capped at INR 1,200 per employee per day.\n", encoding="utf-8")
    name, kind, sections = extract_policy_document(path)
    assert name == "policy.txt" and kind == "txt"
    assert sections[0].heading == "Meals"
    assert "INR 1,200" in sections[0].text


def test_txt_rejects_empty_unsupported_and_oversized_files(tmp_path):
    empty = tmp_path / "empty.txt"
    empty.write_text(" ", encoding="utf-8")
    with pytest.raises(ValueError, match="No selectable text"):
        extract_policy_document(empty)
    unsupported = tmp_path / "policy.rtf"
    unsupported.write_text("text", encoding="utf-8")
    with pytest.raises(ValueError, match="PDF, TXT, or DOCX"):
        extract_policy_document(unsupported)
    large = tmp_path / "large.txt"
    large.write_bytes(b"x" * (10 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="10 MB"):
        extract_policy_document(large)


def test_pdf_extraction_preserves_page_numbers_and_reports_scanned_pdf(tmp_path):
    path = tmp_path / "policy.pdf"
    path.write_bytes(b"synthetic-pdf")
    fake_reader = SimpleNamespace(pages=[SimpleNamespace(extract_text=lambda: "MEALS\nMeal cap applies."), SimpleNamespace(extract_text=lambda: "")])
    with patch.dict(sys.modules, {"pypdf": SimpleNamespace(PdfReader=lambda *args, **kwargs: fake_reader)}):
        _, kind, sections = extract_policy_document(path)
    assert kind == "pdf" and sections[0].page_number == 1
    assert sections[0].heading == "MEALS"

    fake_reader.pages = [SimpleNamespace(extract_text=lambda: "")]
    with patch.dict(sys.modules, {"pypdf": SimpleNamespace(PdfReader=lambda *args, **kwargs: fake_reader)}):
        with pytest.raises(ValueError, match="scanned PDFs require OCR"):
            extract_policy_document(path)


def test_docx_extraction_uses_heading_styles_and_tables(tmp_path):
    pytest.importorskip("docx")
    from docx import Document
    path = tmp_path / "policy.docx"
    document = Document()
    document.add_heading("Meals", level=1)
    document.add_paragraph("Daily meal cap is INR 1,200.")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Category"
    table.cell(0, 1).text = "Limit"
    document.save(path)
    _, kind, sections = extract_policy_document(path)
    assert kind == "docx"
    assert any(section.heading == "Meals" for section in sections)
    assert any("Category | Limit" in section.text for section in sections)


def test_chunking_preserves_clause_boundaries_heading_and_overlap():
    sections = [
        PolicySection("Clause one. " + ("The employee must retain the itemized receipt. " * 12), "Receipts", 2),
        PolicySection("The next section limits daily meals to INR 1,200.", "Meals", 3),
    ]
    chunks = chunk_policy_sections(sections, max_chars=240, overlap_chars=40)
    assert len(chunks) > 2
    assert chunks[0].heading == "Receipts" and chunks[0].page_number == 2
    assert chunks[-1].heading == "Meals" and chunks[-1].page_number == 3
    assert all(len(chunk.text) <= 240 for chunk in chunks)
    assert any(chunks[index].text[-20:] in chunks[index + 1].text for index in range(len(chunks) - 1))


def test_chunking_rejects_invalid_limits():
    with pytest.raises(ValueError):
        chunk_policy_sections([PolicySection("text")], max_chars=100, overlap_chars=0)

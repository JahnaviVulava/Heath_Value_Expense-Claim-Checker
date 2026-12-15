"""Text extraction and clause-aware chunking for operator-supplied policy files."""

from dataclasses import dataclass
from pathlib import Path
import re
import unicodedata

MAX_POLICY_FILE_BYTES = 10 * 1024 * 1024
SUPPORTED_TYPES = {".pdf": "pdf", ".txt": "txt", ".docx": "docx"}


@dataclass(frozen=True)
class PolicySection:
    text: str
    heading: str | None = None
    page_number: int | None = None


@dataclass(frozen=True)
class PolicyChunk:
    ordinal: int
    text: str
    heading: str | None
    page_number: int | None


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("\u00a0", " ")
    text = "".join(ch if ch in "\n\t" or unicodedata.category(ch)[0] != "C" else " " for ch in text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _heading(line: str) -> bool:
    value = line.strip()
    return bool(value and (value.startswith("#") or re.match(r"^(?:section|clause|rule|policy)\s+[A-Z0-9.-]+\b", value, re.I)
                           or (len(value) <= 100 and value.isupper())))


def _text_sections(text: str, page_number: int | None = None) -> list[PolicySection]:
    sections: list[PolicySection] = []
    heading = None
    body: list[str] = []
    for raw in text.splitlines():
        line = _clean(raw)
        if not line:
            continue
        if _heading(line):
            if body:
                sections.append(PolicySection("\n".join(body), heading, page_number))
                body = []
            heading = line.lstrip("# ").strip()
        else:
            body.append(line)
    if body:
        sections.append(PolicySection("\n".join(body), heading, page_number))
    if not sections and _clean(text):
        sections.append(PolicySection(_clean(text), None, page_number))
    return sections


def extract_policy_document(path: str | Path) -> tuple[str, str, list[PolicySection]]:
    file_path = Path(path)
    extension = file_path.suffix.lower()
    if extension not in SUPPORTED_TYPES:
        raise ValueError("Policy files must be PDF, TXT, or DOCX.")
    if not file_path.is_file() or file_path.stat().st_size == 0:
        raise ValueError("Policy file is missing or empty.")
    if file_path.stat().st_size > MAX_POLICY_FILE_BYTES:
        raise ValueError("Policy file exceeds the 10 MB limit.")

    if extension == ".txt":
        raw = file_path.read_text(encoding="utf-8-sig")
        sections = _text_sections(raw)
    elif extension == ".docx":
        try:
            from docx import Document
        except ImportError:
            raise RuntimeError("DOCX ingestion requires python-docx; install the declared document dependencies.") from None
        document = Document(str(file_path))
        items: list[PolicySection] = []
        heading = None
        body: list[str] = []
        for paragraph in document.paragraphs:
            value = _clean(paragraph.text)
            if not value:
                continue
            if paragraph.style and paragraph.style.name.lower().startswith("heading"):
                if body:
                    items.append(PolicySection("\n".join(body), heading, None))
                    body = []
                heading = value
            else:
                body.append(value)
        if body:
            items.append(PolicySection("\n".join(body), heading, None))
        for table in document.tables:
            table_text = "\n".join(" | ".join(_clean(cell.text) for cell in row.cells) for row in table.rows)
            if table_text.strip():
                items.append(PolicySection(_clean(table_text), heading, None))
        sections = items
    else:
        try:
            from pypdf import PdfReader
        except ImportError:
            raise RuntimeError("PDF ingestion requires pypdf; install the declared document dependencies.") from None
        try:
            reader = PdfReader(str(file_path), strict=True)
            sections = []
            for page_number, page in enumerate(reader.pages, start=1):
                page_text = _clean(page.extract_text() or "")
                if page_text:
                    sections.extend(_text_sections(page_text, page_number))
        except Exception:
            raise ValueError("PDF could not be read as a text-based policy document.") from None

    sections = [PolicySection(_clean(section.text), section.heading, section.page_number)
                for section in sections if _clean(section.text)]
    if not sections:
        raise ValueError("No selectable text was found; scanned PDFs require OCR before ingestion.")
    return file_path.name, SUPPORTED_TYPES[extension], sections


def chunk_policy_sections(sections: list[PolicySection], *, max_chars: int = 1800, overlap_chars: int = 240) -> list[PolicyChunk]:
    if max_chars < 200 or overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("Chunk size must be at least 200 characters and overlap smaller than chunk size.")
    result: list[PolicyChunk] = []
    current_text = ""
    current_heading = None
    current_page = None

    def emit(value: str, heading: str | None, page: int | None) -> None:
        normalized = _clean(value)
        if normalized:
            result.append(PolicyChunk(len(result), normalized, heading, page))

    for section in sections:
        heading = section.heading
        source_text = section.text
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", source_text) if p.strip()]
        if not paragraphs:
            paragraphs = [source_text.strip()]
        for paragraph in paragraphs:
            if len(paragraph) > max_chars:
                if current_text:
                    emit(current_text, current_heading, current_page)
                    current_text = ""
                sentences = re.split(r"(?<=[.!?;])\s+", paragraph)
                piece = ""
                for sentence in sentences:
                    if len(sentence) > max_chars:
                        words = sentence.split()
                        for word in words:
                            candidate = f"{piece} {word}".strip()
                            if piece and len(candidate) > max_chars:
                                emit(piece, heading, section.page_number)
                                tail = piece[-overlap_chars:] if overlap_chars else ""
                                piece = f"{tail} {word}".strip()
                            else:
                                piece = candidate
                    else:
                        candidate = f"{piece} {sentence}".strip()
                        if piece and len(candidate) > max_chars:
                            emit(piece, heading, section.page_number)
                            tail = piece[-overlap_chars:] if overlap_chars else ""
                            piece = f"{tail} {sentence}".strip()
                        else:
                            piece = candidate
                if piece:
                    emit(piece, heading, section.page_number)
                continue
            candidate = f"{current_text}\n\n{paragraph}".strip()
            if current_text and (heading != current_heading or section.page_number != current_page or len(candidate) > max_chars):
                emit(current_text, current_heading, current_page)
                tail = current_text[-overlap_chars:] if overlap_chars else ""
                current_text = f"{tail}\n{paragraph}".strip() if len(f"{tail}\n{paragraph}") <= max_chars else paragraph
            else:
                current_text = candidate
            current_heading, current_page = heading, section.page_number
    if current_text:
        emit(current_text, current_heading, current_page)
    return result

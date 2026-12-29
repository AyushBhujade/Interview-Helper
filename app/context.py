"""Load the optional resume or job description from a file."""

from pathlib import Path


def load_document(path: str) -> str:
    suffix = Path(path).suffix.lower()
    if suffix == ".pdf":
        from pypdf import PdfReader

        return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages).strip()
    if suffix == ".docx":
        from docx import Document

        doc = Document(path)
        lines = [p.text for p in doc.paragraphs]
        # Many resume templates keep their content in tables.
        lines += [c.text for t in doc.tables for row in t.rows for c in row.cells]
        return "\n".join(lines).strip()
    return Path(path).read_text(encoding="utf-8", errors="replace").strip()

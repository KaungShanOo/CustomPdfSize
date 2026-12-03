import io
import os
import sys

import pytest
from PyPDF2 import PdfWriter

# Make the project root importable (ComPdf.py, app.py live there)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MB = 1024 * 1024


def make_pdf_bytes(pages=1):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


@pytest.fixture
def pdf_bytes():
    return make_pdf_bytes()


@pytest.fixture
def pdf_file(tmp_path, pdf_bytes):
    path = tmp_path / 'input.pdf'
    path.write_bytes(pdf_bytes)
    return path


@pytest.fixture
def oversized_pdf_bytes(pdf_bytes):
    """A PDF of ~2 MB whose %%EOF marker sits past 1 MB, so it can't be trimmed safely."""
    return pdf_bytes.replace(b'%%EOF', b'%' + b'x' * (2 * MB) + b'\n%%EOF')

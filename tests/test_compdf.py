import io
import os
import tempfile

import pytest
from PyPDF2 import PdfReader

from ComPdf import PdfSizeError, process_pdf
from conftest import MB


def test_pads_to_exact_target_size(pdf_file, tmp_path):
    out = tmp_path / 'out.pdf'
    process_pdf(str(pdf_file), 1, str(out))

    data = out.read_bytes()
    assert len(data) == 1 * MB
    PdfReader(io.BytesIO(data))  # still a readable PDF


@pytest.mark.parametrize('size_mb', [0.5, 2, 3.25])
def test_hits_exact_byte_count_for_various_targets(pdf_file, tmp_path, size_mb):
    out = tmp_path / 'out.pdf'
    process_pdf(str(pdf_file), size_mb, str(out))
    assert os.path.getsize(out) == int(size_mb * MB)


@pytest.mark.parametrize('size_mb', [0, -1])
def test_rejects_non_positive_target(pdf_file, tmp_path, size_mb):
    with pytest.raises(PdfSizeError):
        process_pdf(str(pdf_file), size_mb, str(tmp_path / 'out.pdf'))


def test_refuses_to_corrupt_pdf_that_is_too_large(tmp_path, oversized_pdf_bytes):
    src = tmp_path / 'big.pdf'
    src.write_bytes(oversized_pdf_bytes)
    out = tmp_path / 'out.pdf'

    with pytest.raises(PdfSizeError, match='larger than'):
        process_pdf(str(src), 1, str(out))
    assert not out.exists()


def test_unreadable_pdf_is_copied_and_padded_when_it_fits(tmp_path):
    src = tmp_path / 'broken.pdf'
    src.write_bytes(b'%PDF-1.4\nnot really a pdf\n%%EOF')
    out = tmp_path / 'out.pdf'

    process_pdf(str(src), 1, str(out))
    data = out.read_bytes()
    assert len(data) == 1 * MB
    assert data.startswith(b'%PDF-1.4\nnot really a pdf\n%%EOF')


def test_cleans_up_intermediate_file(pdf_file, tmp_path, monkeypatch):
    work_dir = tmp_path / 'work'
    work_dir.mkdir()
    monkeypatch.setattr(tempfile, 'tempdir', str(work_dir))

    process_pdf(str(pdf_file), 1, str(tmp_path / 'out.pdf'))
    assert list(work_dir.iterdir()) == []

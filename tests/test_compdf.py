import io
import os

import pikepdf
import pytest

from ComPdf import PdfReadError, PdfSizeError, process_pdf
from conftest import MB


def open_images(path):
    pdf = pikepdf.open(path)
    images = [pikepdf.PdfImage(page.Resources.XObject.Im0) for page in pdf.pages]
    return pdf, images


def test_small_pdf_is_left_under_limit_without_padding(write_pdf, text_pdf_bytes, tmp_path):
    out = tmp_path / 'out.pdf'
    result = process_pdf(write_pdf(text_pdf_bytes), 1, str(out))

    assert os.path.getsize(out) == result['final_size'] <= 1 * MB
    assert result['final_size'] < 10 * 1024  # not padded up
    assert result['jpeg_quality'] is None
    pikepdf.open(out)  # still a valid PDF


@pytest.mark.parametrize('size_mb', [0.5, 1, 3.25])
def test_exact_mode_hits_exact_byte_count(write_pdf, text_pdf_bytes, tmp_path, size_mb):
    out = tmp_path / 'out.pdf'
    result = process_pdf(write_pdf(text_pdf_bytes), size_mb, str(out), exact=True)

    assert os.path.getsize(out) == result['final_size'] == int(size_mb * MB)
    assert result['exact'] is True
    pikepdf.open(out)


def test_photo_pdf_is_shrunk_under_limit(write_pdf, photo_pdf_bytes, tmp_path):
    assert len(photo_pdf_bytes) > 5 * MB  # sanity check on the fixture
    out = tmp_path / 'out.pdf'
    result = process_pdf(write_pdf(photo_pdf_bytes), 1, str(out))

    assert os.path.getsize(out) <= 1 * MB
    assert result['images_recompressed'] is True
    assert result['jpeg_quality'] is not None
    assert result['original_size'] == len(photo_pdf_bytes)

    pdf, images = open_images(out)
    assert len(pdf.pages) == 2
    for image in images:
        assert image.filters == ['/DCTDecode']
        image.as_pil_image()  # decodes cleanly


def test_images_untouched_when_lossless_is_enough(write_pdf, photo_pdf_bytes, tmp_path):
    out = tmp_path / 'out.pdf'
    result = process_pdf(write_pdf(photo_pdf_bytes), 50, str(out))

    assert result['jpeg_quality'] is None
    _, images = open_images(out)
    assert all(image.filters == ['/FlateDecode'] for image in images)


def test_uses_mildest_level_that_fits(write_pdf, photo_pdf_bytes, tmp_path):
    loose = process_pdf(write_pdf(photo_pdf_bytes), 4, str(tmp_path / 'loose.pdf'))
    tight = process_pdf(write_pdf(photo_pdf_bytes), 0.3, str(tmp_path / 'tight.pdf'))

    assert loose['jpeg_quality'] > tight['jpeg_quality']
    assert loose['final_size'] > tight['final_size']


@pytest.mark.parametrize('size_mb', [0, -1, float('nan'), float('inf')])
def test_rejects_invalid_target(write_pdf, text_pdf_bytes, tmp_path, size_mb):
    with pytest.raises(PdfSizeError):
        process_pdf(write_pdf(text_pdf_bytes), size_mb, str(tmp_path / 'out.pdf'))


def test_raises_when_pdf_cannot_fit(write_pdf, incompressible_pdf_bytes, tmp_path):
    out = tmp_path / 'out.pdf'
    with pytest.raises(PdfSizeError, match='Choose a larger target size'):
        process_pdf(write_pdf(incompressible_pdf_bytes), 0.1, str(out))
    assert not out.exists()


def test_unreadable_pdf_raises_read_error(write_pdf, tmp_path):
    with pytest.raises(PdfReadError):
        process_pdf(write_pdf(b'this is not a pdf'), 1, str(tmp_path / 'out.pdf'))


def test_password_protected_pdf_raises_read_error(write_pdf, text_pdf_bytes, tmp_path):
    pdf = pikepdf.open(io.BytesIO(text_pdf_bytes))
    buf = io.BytesIO()
    pdf.save(buf, encryption=pikepdf.Encryption(owner='owner', user='secret'))

    with pytest.raises(PdfReadError, match='password'):
        process_pdf(write_pdf(buf.getvalue()), 1, str(tmp_path / 'out.pdf'))


def add_photoshop_private_data(pdf_bytes, size=3 * MB):
    """Attach a large editor-private blob under /PieceInfo, like Photoshop does."""
    pdf = pikepdf.open(io.BytesIO(pdf_bytes))
    blob = pdf.make_stream(b'8BIMLayr' + os.urandom(size))
    page = pdf.pages[0].obj
    page.PieceInfo = pikepdf.Dictionary(
        AdobePhotoshop=pikepdf.Dictionary(Private=pikepdf.Dictionary(StandardImageFileData=blob))
    )
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def test_editor_private_data_is_stripped_losslessly(write_pdf, text_pdf_bytes, tmp_path):
    bloated = add_photoshop_private_data(text_pdf_bytes)
    assert len(bloated) > 3 * MB
    out = tmp_path / 'out.pdf'

    result = process_pdf(write_pdf(bloated), 0.1, str(out))

    assert result['final_size'] < 10 * 1024
    assert result['jpeg_quality'] is None  # no image quality lost
    output_pdf = pikepdf.open(out)
    assert '/PieceInfo' not in output_pdf.pages[0].obj


def test_images_still_shrunk_after_private_data_is_stripped(write_pdf, photo_pdf_bytes, tmp_path):
    bloated = add_photoshop_private_data(photo_pdf_bytes)
    out = tmp_path / 'out.pdf'

    result = process_pdf(write_pdf(bloated), 0.5, str(out))

    assert os.path.getsize(out) <= 0.5 * MB
    assert result['images_recompressed'] is True


def test_limit_counts_a_megabyte_as_one_million_bytes(write_pdf, photo_pdf_bytes, tmp_path):
    # Some websites count 1 MB as 1,000,000 bytes, so the result must fit that too
    result = process_pdf(write_pdf(photo_pdf_bytes), 1, str(tmp_path / 'out.pdf'))
    assert result['final_size'] <= 1_000_000
    assert result['target_size'] == 1_000_000


def test_render_first_page_writes_png(write_pdf, photo_pdf_bytes, tmp_path):
    from PIL import Image
    from preview import PREVIEW_WIDTH, render_first_page

    png = tmp_path / 'page1.png'
    render_first_page(write_pdf(photo_pdf_bytes), str(png))

    with Image.open(png) as image:
        assert image.format == 'PNG'
        assert image.width == PREVIEW_WIDTH


def test_preview_skipped_when_page_images_are_too_large(write_pdf, photo_pdf_bytes, tmp_path, monkeypatch):
    import preview

    monkeypatch.setattr(preview, 'MAX_PAGE_IMAGE_PIXELS', 1_000_000)  # fixture page has 2.8 MP
    png = tmp_path / 'page1.png'
    with pytest.raises(preview.PreviewTooExpensive):
        preview.render_first_page(write_pdf(photo_pdf_bytes), str(png))
    assert not png.exists()

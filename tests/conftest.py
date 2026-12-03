import io
import os
import sys
import zlib

import pikepdf
import pytest
from pikepdf import Dictionary, Name
from PIL import Image

# Make the project root importable (ComPdf.py, app.py live there)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MB = 1024 * 1024


def _to_bytes(pdf):
    buf = io.BytesIO()
    pdf.save(buf)
    return buf.getvalue()


def make_text_pdf_bytes():
    """A small PDF with one page of text and no images."""
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(612, 792))
    pdf.pages[0].Contents = pdf.make_stream(b'BT /F1 24 Tf 72 700 Td (Hello) Tj ET')
    return _to_bytes(pdf)


def make_photo_pdf_bytes(pages=2, size=(2000, 1400)):
    """A PDF whose bulk is large, photo-like images stored losslessly (like a scan)."""
    pdf = pikepdf.new()
    gradient = Image.linear_gradient('L').resize(size).convert('RGB')
    for _ in range(pages):
        noise = Image.effect_noise(size, 40).convert('RGB')
        img = Image.blend(noise, gradient, 0.6)
        xobj = pikepdf.Stream(pdf, zlib.compress(img.tobytes()))
        xobj.Type = Name.XObject
        xobj.Subtype = Name.Image
        xobj.Width, xobj.Height = img.size
        xobj.ColorSpace = Name.DeviceRGB
        xobj.BitsPerComponent = 8
        xobj.Filter = Name.FlateDecode
        pdf.add_blank_page(page_size=(612, 428))
        page = pdf.pages[-1]
        page.Resources = Dictionary(XObject=Dictionary(Im0=xobj))
        page.Contents = pdf.make_stream(b'q 612 0 0 428 0 0 cm /Im0 Do Q')
    return _to_bytes(pdf)


def make_incompressible_pdf_bytes(size=1 * MB):
    """A PDF whose bulk is random data in a content stream: no images to shrink."""
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(612, 792))
    pdf.pages[0].Contents = pdf.make_stream(b'% ' + os.urandom(size).hex().encode() + b'\n')
    return _to_bytes(pdf)


@pytest.fixture(scope='session')
def text_pdf_bytes():
    return make_text_pdf_bytes()


@pytest.fixture(scope='session')
def photo_pdf_bytes():
    return make_photo_pdf_bytes()


@pytest.fixture(scope='session')
def incompressible_pdf_bytes():
    return make_incompressible_pdf_bytes()


@pytest.fixture
def write_pdf(tmp_path):
    def _write(data, name='input.pdf'):
        path = tmp_path / name
        path.write_bytes(data)
        return str(path)
    return _write

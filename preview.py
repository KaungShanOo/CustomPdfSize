"""Render the first page of a PDF to a PNG, for before/after previews."""
import pikepdf
import pypdfium2 as pdfium

PREVIEW_WIDTH = 1000    # px; large enough to judge whether text is readable
MAX_PREVIEW_HEIGHT = 2000  # px; guards against very tall pages

# pdfium decodes every image on the page at full resolution, whatever the
# preview size. Skip pages whose images add up to more than this many pixels
# (~40 MP is ~120 MB decoded) so a preview can't exhaust a small server's RAM.
MAX_PAGE_IMAGE_PIXELS = 40_000_000


class PreviewTooExpensive(Exception):
    """Page 1 has too much image data to render safely."""


def first_page_image_pixels(pdf_path):
    """Total pixel count of all images drawn on page 1 (including nested ones)."""
    pdf = pikepdf.open(pdf_path)
    try:
        total = 0
        for image in pdf.pages[0].get_images().values():
            total += int(image.get('/Width', 0)) * int(image.get('/Height', 0))
        return total
    finally:
        pdf.close()


def render_first_page(pdf_path, png_path, width=PREVIEW_WIDTH):
    pixels = first_page_image_pixels(pdf_path)
    if pixels > MAX_PAGE_IMAGE_PIXELS:
        raise PreviewTooExpensive(f'page 1 has {pixels / 1e6:.0f} MP of images')

    pdf = pdfium.PdfDocument(pdf_path)
    try:
        page = pdf[0]
        page_width, page_height = page.get_size()  # in points
        scale = min(width / page_width, MAX_PREVIEW_HEIGHT / page_height)
        image = page.render(scale=scale).to_pil()
        image.save(png_path, format='PNG')
    finally:
        pdf.close()

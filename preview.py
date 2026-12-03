"""Render the first page of a PDF to a PNG, for before/after previews."""
import pypdfium2 as pdfium

PREVIEW_WIDTH = 1000    # px; large enough to judge whether text is readable
MAX_PREVIEW_HEIGHT = 2000  # px; guards against very tall pages


def render_first_page(pdf_path, png_path, width=PREVIEW_WIDTH):
    pdf = pdfium.PdfDocument(pdf_path)
    try:
        page = pdf[0]
        page_width, page_height = page.get_size()  # in points
        scale = min(width / page_width, MAX_PREVIEW_HEIGHT / page_height)
        image = page.render(scale=scale).to_pil()
        image.save(png_path, format='PNG')
    finally:
        pdf.close()

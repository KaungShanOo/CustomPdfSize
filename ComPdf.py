"""Shrink a PDF to fit under a size limit, optionally padding it to an exact size.

Strategy:
1. Lossless pass: rewrite the PDF with pikepdf (uncompressed streams
   compressed, object streams, unreferenced objects dropped) and strip data that viewers never
   display (editor-private /PieceInfo, e.g. Photoshop layers, and page
   thumbnails). If that fits, no visible quality is lost.
2. Lossy passes: re-encode embedded images as JPEG, downscaling and lowering
   quality step by step (``LEVELS``). The mildest level that fits is used.
3. Optional exact-size mode: pad the result with a PDF comment after %%EOF so
   the file is exactly the target number of bytes.
"""
import io
import math

import pikepdf
from pikepdf import Name, PdfImage
from PIL import Image

MB = 1024 * 1024
# Websites disagree on what "1 MB" means (1,048,576 or 1,000,000 bytes).
# When fitting under a limit, use the smaller one so the file passes either way.
LIMIT_MB = 1000 * 1000

# (max image side in pixels, JPEG quality), from mildest to strongest
LEVELS = [
    (2400, 85),
    (2000, 75),
    (1600, 65),
    (1300, 55),
    (1000, 45),
    (800, 35),
    (600, 30),
    (450, 25),
]

# Images smaller than this (raw stream bytes) are not worth re-encoding
MIN_IMAGE_BYTES = 8 * 1024


class PdfProcessingError(ValueError):
    """Base class for errors that should be shown to the user."""


class PdfReadError(PdfProcessingError):
    """The input could not be opened as a PDF (corrupt or password-protected)."""


class PdfSizeError(PdfProcessingError):
    """The PDF cannot be brought under the requested size."""


def _open(src_bytes):
    try:
        return pikepdf.open(io.BytesIO(src_bytes))
    except pikepdf.PasswordError:
        raise PdfReadError('This PDF is password-protected. Remove the password and try again.')
    except pikepdf.PdfError as e:
        raise PdfReadError(f'Could not read this PDF: {e}')


# Keys that hold data PDF viewers never display:
# /PieceInfo: private data of the editing app (Photoshop layers, Illustrator
#   source), only used to re-edit the file in that app; can be tens of MB.
# /Thumb: embedded page thumbnails; viewers generate their own.
PRIVATE_KEYS = ('/PieceInfo', '/Thumb')


def _strip_private_data(pdf):
    for obj in pdf.objects:
        if isinstance(obj, (pikepdf.Dictionary, pikepdf.Stream)):
            for key in PRIVATE_KEYS:
                if key in obj:
                    del obj[key]
    for key in PRIVATE_KEYS:
        if key in pdf.Root:
            del pdf.Root[key]


def _save(pdf):
    out = io.BytesIO()
    pdf.remove_unreferenced_resources()
    pdf.save(
        out,
        compress_streams=True,
        # recompress_flate re-encodes every already-compressed stream. On a
        # 13 MB scan it took 1.8 s (~35 s on a small cloud CPU) and saved
        # nothing, so it's off.
        recompress_flate=False,
        object_stream_mode=pikepdf.ObjectStreamMode.generate,
    )
    return out.getvalue()


def _is_shrinkable_image(obj):
    """True for image XObjects that are worth re-encoding as JPEG."""
    if not (isinstance(obj, pikepdf.Stream) and obj.get('/Subtype') == Name.Image):
        return False
    if obj.get('/ImageMask', False) or int(obj.get('/BitsPerComponent', 8)) == 1:
        return False  # stencil masks and 1-bit scans compress better as they are
    return len(obj.read_raw_bytes()) >= MIN_IMAGE_BYTES


def _recompress_image(obj, max_side, quality):
    """Re-encode one image XObject as JPEG in place. Returns True if it was replaced."""
    raw_len = len(obj.read_raw_bytes())

    try:
        image = PdfImage(obj).as_pil_image()
    except Exception:
        return False  # unsupported colour space or encoding: leave untouched

    if image.mode == 'L':
        colorspace = Name.DeviceGray
    else:
        image = image.convert('RGB')
        colorspace = Name.DeviceRGB

    if max(image.size) > max_side:
        image.thumbnail((max_side, max_side), Image.LANCZOS)

    buf = io.BytesIO()
    image.save(buf, format='JPEG', quality=quality, optimize=True)
    data = buf.getvalue()
    if len(data) >= raw_len:
        return False

    obj.write(data, filter=Name.DCTDecode)
    obj.Width, obj.Height = image.size
    obj.ColorSpace = colorspace
    obj.BitsPerComponent = 8
    for key in ('/DecodeParms', '/Decode'):
        if key in obj:
            del obj[key]
    # A colour-key mask (array) no longer matches JPEG-altered colours
    if isinstance(obj.get('/Mask'), pikepdf.Array):
        del obj['/Mask']
    return True


def _compress_images(src_bytes, max_side, quality):
    pdf = _open(src_bytes)
    for obj in pdf.objects:
        if _is_shrinkable_image(obj):
            _recompress_image(obj, max_side, quality)
    return _save(pdf)


def _pad(data, target_bytes):
    """Append a PDF comment after %%EOF so the file is exactly target_bytes long."""
    padding_needed = target_bytes - len(data)
    if padding_needed <= 0:
        return data
    if padding_needed >= 3:
        return data + b'\n% ' + b'0' * (padding_needed - 3)
    return data + b' ' * padding_needed


def _fmt(size):
    return f'{size / MB:.2f} MB'


def process_pdf(input_pdf, size_mb, output_pdf, exact=False):
    """Shrink input_pdf to at most size_mb and write it to output_pdf.

    The limit counts 1 MB as 1,000,000 bytes, so the result fits under
    size_mb however a website counts megabytes. With exact=True the result is
    padded to exactly size_mb with 1 MB = 1,048,576 bytes.
    Returns a dict describing the result (sizes in bytes).
    Raises PdfReadError or PdfSizeError (both PdfProcessingError) on failure.
    """
    if not isinstance(size_mb, (int, float)) or not math.isfinite(size_mb) or size_mb <= 0:
        raise PdfSizeError('Target size must be greater than 0 MB.')

    target_bytes = int(size_mb * (MB if exact else LIMIT_MB))
    with open(input_pdf, 'rb') as f:
        original = f.read()

    # Step 1: lossless. Keep whichever of original / rewritten is smaller.
    pdf = _open(original)
    _strip_private_data(pdf)
    lossless = _save(pdf)
    best = min(original, lossless, key=len)
    # Look for images in the cleaned file, so data that was only referenced
    # by stripped keys (e.g. Photoshop's own composite image) is ignored.
    # (Keep the Pdf in a variable: its objects become null once it's freed.)
    cleaned = _open(lossless)
    has_images = any(_is_shrinkable_image(obj) for obj in cleaned.objects)
    level_used = None

    # Step 2: lossy image compression, only if needed. Levels are ordered from
    # mildest to strongest, so binary-search for the mildest one that fits.
    # Lossy passes start from the cleaned lossless output.
    if len(best) > target_bytes and not has_images:
        raise PdfSizeError(
            f'This PDF could only be reduced to {_fmt(len(best))}, which is still larger than the '
            f'{size_mb:g} MB target. It has no large images to shrink (its size comes from '
            f'text, fonts or vector graphics). Choose a larger target size.'
        )

    if len(best) > target_bytes:
        smallest = best
        lo, hi = 0, len(LEVELS) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            candidate = _compress_images(lossless, *LEVELS[mid])
            if len(candidate) < len(smallest):
                smallest = candidate
            if len(candidate) <= target_bytes:
                best, level_used = candidate, mid
                hi = mid - 1
            else:
                lo = mid + 1

        if level_used is None:
            raise PdfSizeError(
                f'This PDF could only be reduced to {_fmt(len(smallest))}, which is still larger '
                f'than the {size_mb:g} MB target. Choose a larger target size.'
            )

    compressed_size = len(best)
    if exact:
        best = _pad(best, target_bytes)

    with open(output_pdf, 'wb') as f:
        f.write(best)

    return {
        'original_size': len(original),
        'compressed_size': compressed_size,
        'final_size': len(best),
        'target_size': target_bytes,
        'exact': exact,
        'images_recompressed': level_used is not None,
        'jpeg_quality': LEVELS[level_used][1] if level_used is not None else None,
    }

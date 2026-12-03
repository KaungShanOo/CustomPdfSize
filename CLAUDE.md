# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A small Flask web app that shrinks an uploaded PDF to fit **under** a size limit (the use case is websites with strict upload limits). Optionally it pads the result to **exactly** the target size (`size_mb * 1024 * 1024` bytes).

## Commands

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python app.py          # serves on 0.0.0.0:$PORT, default 3000
```

Tests (pytest, run in CI by `.github/workflows/tests.yml` on Python 3.12):

```bash
pip install -r requirements-dev.txt
pytest                                   # all tests
pytest tests/test_app.py::test_photo_pdf_round_trip_fits_limit   # single test
```

`tests/conftest.py` puts the repo root on `sys.path` and builds PDFs in memory with pikepdf + Pillow (text-only, scan-like images, incompressible content; session-scoped fixtures). App tests monkeypatch `app.UPLOAD_FOLDER`/`OUTPUT_FOLDER` to `tmp_path`. There is no linter or build step. To exercise the core logic without the web UI:

```bash
python -c "from ComPdf import process_pdf; print(process_pdf('in.pdf', 2, 'out.pdf', exact=False))"
```

## Architecture

- `ComPdf.py` — `process_pdf(input_pdf, size_mb, output_pdf, exact=False)` returns a dict (`original_size`, `compressed_size`, `final_size`, `target_size`, `exact`, `images_recompressed`, `jpeg_quality`). Everything is done in memory; no intermediate files.
  1. Lossless: `_strip_private_data` deletes `/PieceInfo` (editor-private data, e.g. Photoshop layers, often most of the file) and `/Thumb` everywhere, then pikepdf save (compress_streams, object streams, no recompress_flate), unreferenced resources removed. Keeps the smaller of original vs rewritten. Image detection and the lossy passes then work on this cleaned output, so objects only reachable from stripped keys are ignored.
  - pikepdf gotcha: keep a `Pdf` in a variable while using its objects (`_open(x).objects` can yield destroyed/null objects once the temporary `Pdf` is freed).
  2. If still too big and the PDF has shrinkable images (`_is_shrinkable_image`: not stencil masks, not 1-bit, raw ≥ 8 KB), binary-search `LEVELS` (max side px, JPEG quality; mildest first) for the mildest level that fits. Each attempt re-opens the cleaned lossless output and re-encodes images via `PdfImage.as_pil_image()` → JPEG (`DCTDecode`); an image is only replaced if the JPEG is smaller. Colour-key `/Mask` arrays are dropped; `/SMask` is kept.
  3. `exact=True` pads with a PDF comment (`\n% 000…`) after `%%EOF`.
  - The limit uses `LIMIT_MB` = 1,000,000 bytes per MB (sites disagree on what "1 MB" means); `exact=True` uses `MB` = 1,048,576.
  - Errors for the user subclass `PdfProcessingError`: `PdfReadError` (corrupt / password-protected) and `PdfSizeError` (invalid target or can't fit). Never truncate a PDF to hit a size.
- `app.py` — the Flask app (`app:app`). Local dev: `python app.py`; production: gunicorn via `render.yaml` / `Procfile`. `MAX_UPLOAD_MB` env var sets the upload cap (default 100, 50 on Render); 413 has a friendly handler. Routes: `/` (upload form + POST processing), `/download/<file_id>`, `/preview/<file_id>/<original|compressed>.png`, `/favicon.{ico,svg}` (from `static/`). After processing, `make_previews` renders page 1 of input and output with `preview.render_first_page` (pypdfium2) into `outputs/<uuid>_<kind>.png`; any rendering failure is logged and the result page says "Preview not available". `preview.py` refuses (`PreviewTooExpensive`) when page 1's images exceed `MAX_PAGE_IMAGE_PIXELS` (40 MP), because pdfium decodes images at full resolution: a 12-image page used ~450 MB. Uploads go to `<tmp>/custompdf/uploads/<uuid>.pdf` (deleted after processing) and outputs to `<tmp>/custompdf/outputs/<uuid>.pdf`; `/download/<uuid>` only serves that outputs folder, and the user-facing name `processed_<original>` is passed as `?name=`. Old files are swept after 1 hour on each POST. `size_mb` is a float in 0.05–100; the `exact` checkbox enables padding. `PdfProcessingError` → 400, anything else → 500. 100 MB upload cap.

## Deployment notes

- Live at https://custompdfsize.onrender.com/, deployed on Render's free plan (512 MB RAM, very slow CPU: ~20x slower than a laptop) from `render.yaml`: gunicorn 1 worker / 4 threads, `--timeout 120`, `PYTHON_VERSION` 3.12.8, `MAX_UPLOAD_MB=50`, health check on `/`. Auto-deploys on push to `master`.
  - `app.PROCESSING_LOCK` allows one compression at a time (a request can use ~200–300 MB); the extra threads exist so health checks, downloads and previews are answered during a long compression. With a single thread, a 50 s compression made Render's health check fail and restart the service, wiping `/tmp` outputs.
  - Measure peak RSS and CPU time with a large PDF when changing processing. `recompress_flate` is deliberately off in `_save`: it cost ~35 s per upload on Render and saved nothing on tested files.
- Ghostscript was dropped earlier because installing `gs` on Railway was unreliable; pikepdf, Pillow and pypdfium2 install from pip wheels. Avoid reintroducing system binary dependencies.
- `*.pdf` is gitignored; the `output_*.pdf` files in the repo root are local artifacts from old versions (some are truncated and won't open).

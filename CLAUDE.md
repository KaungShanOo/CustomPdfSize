# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A small Flask web app that takes an uploaded PDF and outputs a copy that is **exactly** a target size in MB (`size_mb * 1024 * 1024` bytes). It compresses first, then pads or trims the file bytes to hit the target.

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
pytest tests/test_app.py::test_upload_and_download_round_trip   # single test
```

`tests/conftest.py` puts the repo root on `sys.path` and builds PDFs in memory with PyPDF2. App tests monkeypatch `app.UPLOAD_FOLDER`/`OUTPUT_FOLDER` to `tmp_path`. There is no linter or build step. To exercise the core logic without the web UI:

```bash
python -c "from ComPdf import process_pdf; process_pdf('in.pdf', 20, 'out.pdf')"
```

## Architecture

- `ComPdf.py` — `process_pdf(input_pdf, size_mb, output_pdf)` is the entire processing pipeline:
  1. `compress_pdf`: PyPDF2 rewrite with `compress_content_streams()` and stripped metadata; on any exception it silently falls back to copying the input.
  2. `pad_to_target`: if smaller than target, appends a PDF comment line (`\n% 000…`) after `%%EOF` so the file stays valid; if larger, truncates to just after the last `%%EOF` and pads with newlines. If `%%EOF` is beyond the target it raises `PdfSizeError` rather than corrupting the file.
  - The intermediate file is a per-run `tempfile.mkstemp` file, deleted afterwards.
- `app.py` — the real entry point (Railway, via `Procfile: web: python app.py`). Routes: `/` (upload form + POST processing), `/download/<filename>`, `/favicon.{ico,svg}` (from `static/`). Uploads go to `<tmp>/custompdf/uploads/<uuid>.pdf` (deleted after processing) and outputs to `<tmp>/custompdf/outputs/<uuid>.pdf`; `/download/<uuid>` only serves that outputs folder, and the user-facing name `processed_<original>` is passed as `?name=`. Old files are swept after 1 hour on each POST. `size_mb` must be an int in 1–100. 100 MB upload cap.

## Deployment notes

- Target platform is Railway (`Procfile`, `runtime.txt` = python-3.12). Recent history shows Ghostscript was dropped in favor of pure-Python PyPDF2 because installing `gs` on Railway was unreliable — avoid reintroducing system binary dependencies.
- `*.pdf` is gitignored; the `output_*.pdf` files in the repo root are local test artifacts.

# CustomPdfSize

[![Tests](https://github.com/KaungShanOo/CustomPdfSize/actions/workflows/tests.yml/badge.svg)](https://github.com/KaungShanOo/CustomPdfSize/actions/workflows/tests.yml)

A small web app that turns any PDF into a file of an **exact** size: upload a PDF, choose a target in MB, and download a valid PDF that is that many bytes, to the byte.

<p align="center">
  <img src="docs/upload.png" alt="Upload page: choose a PDF and a target size in MB" width="49%">
  <img src="docs/result.png" alt="Result page: processing complete with a download button" width="49%">
</p>

## How it works

1. **Compress.** The PDF is rewritten with [PyPDF2](https://pypi.org/project/PyPDF2/): page content streams are compressed and metadata is removed.
2. **Adjust to the exact size.**
   - **Smaller than the target:** the file is padded with a PDF *comment* placed after the `%%EOF` marker. PDF readers ignore comments, so the document still opens normally.
   - **Larger than the target:** only bytes after the final `%%EOF` can be removed without damaging the document. If that's enough, the file is trimmed and then padded to the exact size.
   - **Can't fit:** if the real content is larger than the target, the app returns a clear error instead of producing a corrupt file.

## Design decisions

- **Never corrupt the output.** Trimming is only done where it's provably safe; otherwise the user is told to choose a larger size.
- **Safe with multiple users.** Every upload gets a random UUID, so two people uploading `report.pdf` at the same time never collide, and download URLs can't be guessed. The download route accepts only well-formed IDs and only serves the outputs folder.
- **No leftover files.** Uploads are deleted right after processing, intermediate files are per-request temp files, and processed outputs expire after 1 hour.
- **Validated input.** The target size must be a whole number from 1 to 100 MB, and uploads are capped at 100 MB.
- **Pure Python.** An earlier version used Ghostscript, but installing a system binary on the hosting platform proved unreliable, so it was replaced with PyPDF2.

## Tech stack

Python 3.12 · Flask · PyPDF2 · pytest · GitHub Actions

## Running locally

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:3000/. Set the `PORT` environment variable to use a different port.

The processing step can also be used without the web UI:

```bash
python -c "from ComPdf import process_pdf; process_pdf('input.pdf', 20, 'output.pdf')"
```

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The suite covers exact-size output, rejection of invalid sizes and non-PDF files, the "too large to fit" error, cleanup of uploads and expired outputs, and the download route's protection against guessed or path-traversal filenames. It runs on every push via GitHub Actions.

## Project structure

```
app.py              Flask app: upload form, processing, downloads, cleanup
ComPdf.py           process_pdf(): compression and exact-size adjustment
templates/          Upload and result pages
tests/              pytest suite
Procfile            Start command for Procfile-based hosts (e.g. Railway)
```

## Limitations

- PyPDF2 does not downsample images, so image-heavy or scanned PDFs shrink very little. Stronger compression would need a tool such as Ghostscript or `pikepdf`.
- Processed files are stored on the server's temporary disk and are lost if the server restarts.

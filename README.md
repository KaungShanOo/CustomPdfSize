# CustomPdfSize

[![Tests](https://github.com/KaungShanOo/CustomPdfSize/actions/workflows/tests.yml/badge.svg)](https://github.com/KaungShanOo/CustomPdfSize/actions/workflows/tests.yml)

Many websites (job portals, university and government forms, visa applications) reject PDFs above a strict size limit, often 1–2 MB or less. I built this app to get my PDFs under those limits without installing desktop software: upload a PDF, enter the site's limit, and download a version that fits.

**Live demo: [custompdfsize.onrender.com](https://custompdfsize.onrender.com/)** (free hosting: the first visit after a quiet period can take about a minute while the server wakes up, and large PDFs take longer to process than on a laptop).

<p align="center">
  <img src="docs/upload.png" alt="Upload page: choose a PDF, pick or type the maximum size, optional exact-size padding" width="49%">
  <img src="docs/result.png" alt="Result page: size before and after, page 1 preview of both, and a download button" width="49%">
</p>

## How it works

1. **Lossless pass.** The PDF is rewritten with [pikepdf](https://pikepdf.readthedocs.io/) (built on qpdf): streams are recompressed, objects are packed into object streams, and unused resources are dropped. Data that viewers never display is stripped too: page thumbnails and editor-private data (`/PieceInfo`). Photoshop, for example, stores the full layered document there, which can make up most of the file. If this already fits the limit, no visible quality is lost.
2. **Image pass, only if needed.** Most large PDFs are large because of images (scans, photos, slides). Embedded images are decoded with Pillow, downscaled, and re-encoded as JPEG across 8 levels, from mild (2400 px, quality 85) to strong (450 px, quality 25). A binary search finds the **mildest** level that fits, so images keep as much quality as the limit allows. An image is only replaced when the new version is actually smaller.
3. **Optional exact size.** Some forms need a file of a specific size. With *Pad to exactly this size* checked, the result is padded with a PDF *comment* after the `%%EOF` marker. PDF readers ignore comments, so the document still opens normally.

4. **Preview before downloading.** Page 1 of the original and the compressed file are rendered side by side with [pypdfium2](https://pypi.org/project/pypdfium2/), so you can check the text is still readable before uploading it anywhere. Click a page to see it full size. (Pages carrying an unusually large amount of image data skip the preview, because rendering decodes every image at full resolution and could exhaust a small server's memory.)

If a PDF can't fit (for example, a long text-only document whose size comes from fonts and text), the app says how small it could get and asks for a larger limit, rather than producing a broken file.

### Example results

| Input | Limit | Output | Image quality used |
|---|---|---|---|
| 3-page scan-like PDF, 19.1 MB (synthetic test file) | 5 MB | 3.2 MB | JPEG 85, 2400 px |
| same | 1 MB | 0.46 MB | JPEG 65, 1600 px |
| same | 0.2 MB | 0.19 MB | JPEG 55, 1300 px |
| 1-page PDF saved from Photoshop, 40.2 MB (33.8 MB of it hidden layer data) | 20 MB | 3.56 MB | lossless only (private data stripped) |
| same | 1 MB | 0.70 MB | JPEG 85, 2400 px |
| 9,496-page text-only PDF, 14.6 MB | 11 MB | 10.9 MB | lossless only (no images) |

## Design decisions

- **Least damage first.** Lossless compression always runs first, and image quality is lowered only as far as the limit requires.
- **Never corrupt the output.** If the target can't be reached, the user gets a clear error instead of a truncated file. Password-protected and unreadable PDFs are reported too.
- **Safe with multiple users.** Every upload gets a random UUID, so two people uploading `report.pdf` at the same time never collide, and download URLs can't be guessed. The download route accepts only well-formed IDs and only serves the outputs folder.
- **No leftover files.** Uploads are deleted right after processing, and processed outputs expire after 1 hour.
- **Fits however a site counts megabytes.** Some sites mean 1,048,576 bytes by "1 MB" and others 1,000,000. The limit is treated as 1,000,000 bytes per MB, so the file passes either way. (Exact-size padding uses 1,048,576.)
- **Quick presets and validated input.** Buttons for common limits (500 KB to 20 MB), or type any value from 0.05 to 100 MB. Uploads are capped at 100 MB.
- **No system dependencies.** An earlier version used Ghostscript, but installing a system binary on the hosting platform proved unreliable. pikepdf and Pillow install from pip wheels, so the app deploys anywhere Python runs.

## Tech stack

Python 3.12 · Flask · pikepdf · Pillow · pypdfium2 · pytest · GitHub Actions

## Running locally

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:3000/. Set the `PORT` environment variable to use a different port.

The processing step can also be used without the web UI. It returns the original and final sizes and the JPEG quality used. Pass `exact=True` to pad to the exact size:

```bash
python -c "from ComPdf import process_pdf; print(process_pdf('input.pdf', 2, 'output.pdf'))"
```

## Deploying

The app runs on [Render](https://render.com)'s free plan using the included `render.yaml` Blueprint:

1. In the Render dashboard, choose **New → Blueprint** and select this repository.
2. Render reads `render.yaml` and creates the web service. It installs the requirements and starts the app with gunicorn (one worker with 4 threads, 120 s timeout) on Python 3.12, with `MAX_UPLOAD_MB=50`.
3. Every push to `master` redeploys automatically.

On the free plan the service sleeps when idle, so the first request after a while takes about a minute. The free plan's CPU is slow, so a large PDF can take 30 seconds or more. While one PDF is being compressed, the other threads keep answering health checks, downloads and previews; only one compression runs at a time, so memory stays bounded (about 250 MB peak with two large uploads queued, within the free plan's 512 MB).

Settings (environment variables):

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | 3000 (local) | Port to listen on; Render sets it automatically |
| `MAX_UPLOAD_MB` | 100 | Upload size cap. The whole PDF is held in memory while it's compressed, so keep it lower on small servers |

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The suite builds PDFs in memory (text-only, scan-like images, and incompressible content) and covers fitting under the limit, choosing the mildest image level that fits, exact-size padding, unreadable and password-protected files, invalid sizes, the "can't fit" error, cleanup of uploads and expired outputs, and the download route's protection against guessed or path-traversal filenames. It runs on every push via GitHub Actions.

## Project structure

```
app.py              Flask app: upload form, processing, previews, downloads, cleanup
ComPdf.py           process_pdf(): lossless + image compression, optional exact-size padding
preview.py          Renders page 1 of a PDF to PNG for the before/after preview
templates/          Upload and result pages
tests/              pytest suite
render.yaml         Render Blueprint: build/start commands and settings
Procfile            Same gunicorn start command, for Procfile-based hosts
```

## Limitations

- Text-heavy PDFs (no images) can only be reduced losslessly, typically by 10–30%.
- Stripping `/PieceInfo` means a PDF saved from Photoshop or Illustrator no longer reopens with editable layers in that app. It looks the same in every PDF viewer.
- Images are converted to JPEG, so transparency effects that rely on colour-key masks are dropped, and very aggressive levels make small text in scans hard to read.
- Large PDFs take several seconds, since each image level re-encodes every image.
- Processed files are stored on the server's temporary disk and are lost if the server restarts.

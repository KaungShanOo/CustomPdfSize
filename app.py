from flask import Flask, request, render_template, send_file, redirect, url_for, abort
import math
import os
import re
import tempfile
import threading
import time
import uuid
from werkzeug.utils import secure_filename
from ComPdf import process_pdf, PdfProcessingError
from preview import render_first_page

app = Flask(__name__)
# App-specific folders inside the system temp dir. Files here are temporary:
# they are wiped on container restart and cleaned up after OUTPUT_TTL_SECONDS.
BASE_FOLDER = os.path.join(tempfile.gettempdir(), 'custompdf')
UPLOAD_FOLDER = os.path.join(BASE_FOLDER, 'uploads')
OUTPUT_FOLDER = os.path.join(BASE_FOLDER, 'outputs')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)
# Upload cap. Lower it on small servers (e.g. MAX_UPLOAD_MB=50 on a 512 MB
# instance), since the whole PDF is held in memory while it is compressed.
MAX_UPLOAD_MB = int(os.environ.get('MAX_UPLOAD_MB', 100))
app.config['MAX_CONTENT_LENGTH'] = MAX_UPLOAD_MB * 1024 * 1024

# The server runs several threads so it can answer health checks, downloads
# and previews while a PDF is being compressed, but only one compression runs
# at a time to keep memory within a small instance's limit.
PROCESSING_LOCK = threading.Lock()

OUTPUT_TTL_SECONDS = 60 * 60  # processed files are kept for 1 hour
MIN_SIZE_MB = 0.05  # 50 KB; some upload forms have very small limits
MAX_SIZE_MB = 100

ALLOWED_EXTENSIONS = {'pdf'}
# Output files are stored as <32 hex uuid>.pdf; only names of that shape can be downloaded
OUTPUT_ID_RE = re.compile(r'^[0-9a-f]{32}$')
PREVIEW_KINDS = ('original', 'compressed')

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def cleanup_old_files():
    """Delete processed outputs (and any stray uploads) older than the TTL."""
    cutoff = time.time() - OUTPUT_TTL_SECONDS
    for folder in (UPLOAD_FOLDER, OUTPUT_FOLDER):
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            try:
                if os.path.getmtime(path) < cutoff:
                    os.remove(path)
            except OSError:
                pass

def parse_size_mb(raw):
    try:
        size_mb = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(size_mb) or not MIN_SIZE_MB <= size_mb <= MAX_SIZE_MB:
        return None
    return size_mb

def preview_path(file_id, kind):
    return os.path.join(OUTPUT_FOLDER, f'{file_id}_{kind}.png')

def make_previews(file_id, original_pdf, compressed_pdf):
    """Render page 1 before and after. A preview is a nice-to-have, so failures are ignored."""
    try:
        render_first_page(original_pdf, preview_path(file_id, 'original'))
        render_first_page(compressed_pdf, preview_path(file_id, 'compressed'))
        return True
    except Exception as e:
        app.logger.warning('Preview rendering failed: %s', e)
        for kind in PREVIEW_KINDS:
            if os.path.exists(preview_path(file_id, kind)):
                os.remove(preview_path(file_id, kind))
        return False

def format_size(num_bytes):
    if num_bytes < 1024 * 1024:
        return f'{num_bytes / 1024:.0f} KB'
    return f'{num_bytes / (1024 * 1024):.2f} MB'

@app.route('/', methods=['GET', 'POST'])
def upload_file():
    if request.method == 'POST':
        cleanup_old_files()

        # Check if the post request has the file part
        if 'file' not in request.files:
            return redirect(request.url)
        file = request.files['file']
        # If user does not select file, browser also
        # submit an empty part without filename
        if file.filename == '':
            return redirect(request.url)

        size_mb = parse_size_mb(request.form.get('size_mb', 20))
        if size_mb is None:
            return f'Error: target size must be a number between {MIN_SIZE_MB} and {MAX_SIZE_MB} MB.', 400
        exact = request.form.get('exact') == 'on'

        if file and allowed_file(file.filename):
            original_name = secure_filename(file.filename) or 'document.pdf'
            file_id = uuid.uuid4().hex
            input_path = os.path.join(UPLOAD_FOLDER, f'{file_id}.pdf')
            output_path = os.path.join(OUTPUT_FOLDER, f'{file_id}.pdf')
            file.save(input_path)

            try:
                with PROCESSING_LOCK:
                    result = process_pdf(input_path, size_mb, output_path, exact=exact)
                    has_preview = make_previews(file_id, input_path, output_path)
            except PdfProcessingError as e:
                return f'Error processing PDF: {e}', 400
            except Exception as e:
                if os.path.exists(output_path):
                    os.remove(output_path)
                return f'Error processing PDF: {e}', 500
            finally:
                os.remove(input_path)

            reduction = 1 - result['compressed_size'] / result['original_size']
            return render_template('result.html',
                                   filename=f'processed_{original_name}',
                                   file_id=file_id,
                                   original_size=format_size(result['original_size']),
                                   compressed_size=format_size(result['compressed_size']),
                                   final_size=format_size(result['final_size']),
                                   reduction_percent=max(0, math.floor(reduction * 100)),  # floor: never show 100%
                                   exact=result['exact'],
                                   jpeg_quality=result['jpeg_quality'],
                                   has_preview=has_preview)
        return 'Error: only PDF files are allowed.', 400
    return render_template('upload.html', max_upload_mb=MAX_UPLOAD_MB)

@app.errorhandler(413)
def file_too_large(error):
    return f'Error: the file is larger than the {MAX_UPLOAD_MB} MB upload limit.', 413

@app.route('/download/<file_id>')
def download_file(file_id):
    if not OUTPUT_ID_RE.match(file_id):
        abort(404)
    path = os.path.join(OUTPUT_FOLDER, f'{file_id}.pdf')
    if not os.path.exists(path):
        return 'File not found (processed files expire after 1 hour)', 404
    download_name = secure_filename(request.args.get('name', '')) or 'processed.pdf'
    return send_file(path, as_attachment=True, download_name=download_name)

@app.route('/preview/<file_id>/<kind>.png')
def preview_image(file_id, kind):
    if not OUTPUT_ID_RE.match(file_id) or kind not in PREVIEW_KINDS:
        abort(404)
    path = preview_path(file_id, kind)
    if not os.path.exists(path):
        abort(404)
    return send_file(path, mimetype='image/png')

@app.route('/favicon.ico')
@app.route('/favicon.svg')
def favicon():
    from flask import send_from_directory, make_response
    try:
        response = send_from_directory(
            os.path.join(app.root_path, 'static'),
            'favicon.svg',
            mimetype='image/svg+xml'
        )
        response.headers['Cache-Control'] = 'public, max-age=43200'
        return response
    except:
        # Fallback inline SVG if file not found
        from flask import Response
        svg = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="4" fill="#667eea"/><path d="M8 6h10l6 6v14a2 2 0 01-2 2H8a2 2 0 01-2-2V8a2 2 0 012-2z" fill="white"/><path d="M18 6v6h6" fill="none" stroke="#667eea" stroke-width="1.5"/><text x="16" y="20" font-family="Arial" font-size="9" font-weight="bold" fill="#667eea" text-anchor="middle">PDF</text></svg>'''
        return Response(svg, mimetype='image/svg+xml')

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 3000))
    app.run(host='0.0.0.0', port=port, debug=False)
import io
import os
import re
import time

import pytest

import app as app_module
from conftest import MB


@pytest.fixture
def client(tmp_path, monkeypatch):
    uploads = tmp_path / 'uploads'
    outputs = tmp_path / 'outputs'
    uploads.mkdir()
    outputs.mkdir()
    monkeypatch.setattr(app_module, 'UPLOAD_FOLDER', str(uploads))
    monkeypatch.setattr(app_module, 'OUTPUT_FOLDER', str(outputs))
    app_module.app.config['TESTING'] = True
    with app_module.app.test_client() as client:
        yield client


def upload(client, data, size_mb='1', name='my report.pdf', exact=False):
    form = {'file': (io.BytesIO(data), name), 'size_mb': size_mb}
    if exact:
        form['exact'] = 'on'
    return client.post('/', data=form, content_type='multipart/form-data')


def download_link(response):
    html = response.get_data(as_text=True)
    return re.search(r'href="(/download/[^"]+)"', html).group(1).replace('&amp;', '&')


def test_index_page_renders(client):
    response = client.get('/')
    assert response.status_code == 200
    assert b'<form' in response.data
    assert b'name="exact"' in response.data


def test_photo_pdf_round_trip_fits_limit(client, photo_pdf_bytes):
    response = upload(client, photo_pdf_bytes, size_mb='1')
    assert response.status_code == 200
    assert '→' in response.get_data(as_text=True)  # before → after sizes shown

    download = client.get(download_link(response))
    assert download.status_code == 200
    assert len(download.data) <= 1 * MB
    assert 'filename=processed_my_report.pdf' in download.headers['Content-Disposition']


def test_exact_mode_round_trip(client, text_pdf_bytes):
    response = upload(client, text_pdf_bytes, size_mb='1', exact=True)
    download = client.get(download_link(response))
    assert len(download.data) == 1 * MB


def test_decimal_target_size_is_accepted(client, text_pdf_bytes):
    assert upload(client, text_pdf_bytes, size_mb='0.5').status_code == 200


def test_upload_is_deleted_after_processing(client, text_pdf_bytes):
    upload(client, text_pdf_bytes)
    assert os.listdir(app_module.UPLOAD_FOLDER) == []


def test_files_are_stored_under_random_ids(client, text_pdf_bytes):
    upload(client, text_pdf_bytes, name='same.pdf')
    upload(client, text_pdf_bytes, name='same.pdf')

    pdfs = [name for name in os.listdir(app_module.OUTPUT_FOLDER) if name.endswith('.pdf')]
    assert len(pdfs) == 2
    assert all(re.fullmatch(r'[0-9a-f]{32}\.pdf', name) for name in pdfs)


@pytest.mark.parametrize('size_mb', ['abc', '', '0', '-5', '101', '0.01', 'nan', 'inf'])
def test_invalid_target_size_is_rejected(client, text_pdf_bytes, size_mb):
    assert upload(client, text_pdf_bytes, size_mb=size_mb).status_code == 400


def test_non_pdf_upload_is_rejected(client):
    assert upload(client, b'hello', name='notes.txt').status_code == 400


def test_unreadable_pdf_returns_clear_error(client):
    response = upload(client, b'not really a pdf')
    assert response.status_code == 400
    assert b'Could not read this PDF' in response.data


def test_too_large_pdf_returns_clear_error(client, incompressible_pdf_bytes):
    response = upload(client, incompressible_pdf_bytes, size_mb='0.1')
    assert response.status_code == 400
    assert b'Choose a larger target size' in response.data
    assert os.listdir(app_module.OUTPUT_FOLDER) == []


@pytest.mark.parametrize('path', [
    '/download/my_report.pdf',
    '/download/..%2F..%2Fetc%2Fpasswd',
    '/download/' + 'a' * 32,  # well-formed but nonexistent id
])
def test_download_only_serves_existing_outputs(client, path):
    assert client.get(path).status_code == 404


def test_old_outputs_are_cleaned_up(client, text_pdf_bytes):
    stale = os.path.join(app_module.OUTPUT_FOLDER, 'f' * 32 + '.pdf')
    with open(stale, 'wb') as f:
        f.write(b'old')
    old = time.time() - app_module.OUTPUT_TTL_SECONDS - 60
    os.utime(stale, (old, old))

    upload(client, text_pdf_bytes)
    assert not os.path.exists(stale)


def preview_links(response):
    html = response.get_data(as_text=True)
    return re.findall(r'<img src="(/preview/[0-9a-f]{32}/(?:original|compressed)\.png)"', html)


def test_result_page_shows_before_and_after_previews(client, photo_pdf_bytes):
    response = upload(client, photo_pdf_bytes, size_mb='1')
    links = preview_links(response)
    assert len(links) == 2

    for link in links:
        image = client.get(link)
        assert image.status_code == 200
        assert image.mimetype == 'image/png'
        assert image.data.startswith(b'\x89PNG')


def test_processing_still_succeeds_if_preview_fails(client, text_pdf_bytes, monkeypatch):
    def broken_render(*args, **kwargs):
        raise RuntimeError('renderer unavailable')
    monkeypatch.setattr(app_module, 'render_first_page', broken_render)

    response = upload(client, text_pdf_bytes)
    assert response.status_code == 200
    assert preview_links(response) == []
    assert not any(name.endswith('.png') for name in os.listdir(app_module.OUTPUT_FOLDER))


@pytest.mark.parametrize('path', [
    '/preview/' + 'a' * 32 + '/original.png',      # nonexistent id
    '/preview/' + 'a' * 32 + '/secret.png',        # unknown kind
    '/preview/..%2F..%2Fetc/original.png',          # traversal attempt
])
def test_preview_route_only_serves_existing_previews(client, path):
    assert client.get(path).status_code == 404


def test_result_page_explains_missing_preview(client, photo_pdf_bytes, monkeypatch):
    import preview
    monkeypatch.setattr(preview, 'MAX_PAGE_IMAGE_PIXELS', 1_000_000)

    response = upload(client, photo_pdf_bytes, size_mb='1')
    assert response.status_code == 200
    assert preview_links(response) == []
    assert b'Preview not available' in response.data


def test_upload_page_shows_upload_limit(client):
    assert f'Max {app_module.MAX_UPLOAD_MB} MB'.encode() in client.get('/').data


def test_too_large_upload_gets_friendly_error(client, photo_pdf_bytes, monkeypatch):
    monkeypatch.setitem(app_module.app.config, 'MAX_CONTENT_LENGTH', 1 * MB)
    response = upload(client, photo_pdf_bytes)
    assert response.status_code == 413
    assert b'upload limit' in response.data


def test_only_one_compression_runs_at_a_time(client, text_pdf_bytes, monkeypatch):
    real_process_pdf = app_module.process_pdf
    lock_states = []

    def checking_process_pdf(*args, **kwargs):
        lock_states.append(app_module.PROCESSING_LOCK.locked())
        return real_process_pdf(*args, **kwargs)
    monkeypatch.setattr(app_module, 'process_pdf', checking_process_pdf)

    assert upload(client, text_pdf_bytes).status_code == 200
    assert lock_states == [True]
    assert not app_module.PROCESSING_LOCK.locked()  # released afterwards


def test_reduction_never_shows_100_percent(client, photo_pdf_bytes):
    response = upload(client, photo_pdf_bytes, size_mb='0.05')
    assert response.status_code == 200
    assert b'100% smaller' not in response.data

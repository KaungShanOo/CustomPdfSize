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


def upload(client, data, size_mb='1', name='my report.pdf'):
    return client.post(
        '/',
        data={'file': (io.BytesIO(data), name), 'size_mb': size_mb},
        content_type='multipart/form-data',
    )


def download_link(response):
    html = response.get_data(as_text=True)
    return re.search(r'href="(/download/[^"]+)"', html).group(1).replace('&amp;', '&')


def test_index_page_renders(client):
    response = client.get('/')
    assert response.status_code == 200
    assert b'<form' in response.data


def test_upload_and_download_round_trip(client, pdf_bytes):
    response = upload(client, pdf_bytes)
    assert response.status_code == 200

    download = client.get(download_link(response))
    assert download.status_code == 200
    assert len(download.data) == 1 * MB
    assert 'filename=processed_my_report.pdf' in download.headers['Content-Disposition']


def test_upload_is_deleted_after_processing(client, pdf_bytes):
    upload(client, pdf_bytes)
    assert os.listdir(app_module.UPLOAD_FOLDER) == []


def test_files_are_stored_under_random_ids(client, pdf_bytes):
    upload(client, pdf_bytes, name='same.pdf')
    upload(client, pdf_bytes, name='same.pdf')

    outputs = os.listdir(app_module.OUTPUT_FOLDER)
    assert len(outputs) == 2
    assert all(re.fullmatch(r'[0-9a-f]{32}\.pdf', name) for name in outputs)


@pytest.mark.parametrize('size_mb', ['abc', '', '0', '-5', '101', '1.5'])
def test_invalid_target_size_is_rejected(client, pdf_bytes, size_mb):
    assert upload(client, pdf_bytes, size_mb=size_mb).status_code == 400


def test_non_pdf_upload_is_rejected(client):
    assert upload(client, b'hello', name='notes.txt').status_code == 400


def test_too_large_pdf_returns_clear_error(client, oversized_pdf_bytes):
    response = upload(client, oversized_pdf_bytes)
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


def test_old_outputs_are_cleaned_up(client, pdf_bytes):
    stale = os.path.join(app_module.OUTPUT_FOLDER, 'f' * 32 + '.pdf')
    with open(stale, 'wb') as f:
        f.write(b'old')
    old = time.time() - app_module.OUTPUT_TTL_SECONDS - 60
    os.utime(stale, (old, old))

    upload(client, pdf_bytes)
    assert not os.path.exists(stale)

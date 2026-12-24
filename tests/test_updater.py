import http.server
import io
import json
import ssl
import sys
import threading
import zipfile
from pathlib import Path

import certifi
import pytest

from desktop import updater

TLS = Path(__file__).parent / 'tls'   # 테스트 전용 인증서(만드는 법은 tls/README.md)


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def make_zip(sha, deps, marker):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('studio/__init__.py', '')
        z.writestr('studio/_build.py', f"SHA = '{sha}'\nDEPS = '{deps}'\n")
        z.writestr('studio/marker.py', f'VALUE = {marker!r}\n')
        z.writestr('web/index.html', '<!doctype html>')
    return buf.getvalue()


def fake_net(monkeypatch, tag, blob):
    def urlopen(req, timeout=0, context=None):
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
        url = req.full_url if hasattr(req, 'full_url') else req
        if 'releases/latest' in url:
            return Resp(json.dumps({'tag_name': tag, 'assets': [{'name': updater.ASSET, 'browser_download_url': 'https://x/u.zip'}]}).encode())
        return Resp(blob)
    monkeypatch.setattr(updater.urllib.request, 'urlopen', urlopen)


def test_code_update_is_downloaded_applied_and_imported(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, 'bundled_build', lambda: {'sha': 'aaaaaaaa0000', 'deps': 'D1'})
    fake_net(monkeypatch, 'desktop-windows-bbbbbbbb', make_zip('bbbbbbbb1111', 'D1', 'new'))
    saved_meta, saved_mods = list(sys.meta_path), {k: v for k, v in sys.modules.items() if k.split('.')[0] == 'studio'}
    try:
        root = updater.check_and_apply(tmp_path, log=lambda m: None)
        assert root == tmp_path / 'app-update' / 'current'
        import studio.marker
        assert studio.marker.VALUE == 'new'
        assert (root / 'web' / 'index.html').is_file()
    finally:
        sys.meta_path[:] = saved_meta
        for k in [k for k in sys.modules if k.split('.')[0] == 'studio']:
            del sys.modules[k]
        sys.modules.update(saved_mods)


def test_update_needing_new_libraries_is_not_applied(tmp_path, monkeypatch):
    logs = []
    monkeypatch.setattr(updater, 'bundled_build', lambda: {'sha': 'aaaaaaaa0000', 'deps': 'D1'})
    fake_net(monkeypatch, 'desktop-windows-cccccccc', make_zip('cccccccc2222', 'D2', 'x'))
    assert updater.check_and_apply(tmp_path, log=logs.append) is None
    assert any('전체 zip' in m for m in logs)
    assert not (tmp_path / 'app-update' / 'current').exists()


def test_offline_or_local_build_just_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, 'bundled_build', lambda: None)
    assert updater.check_and_apply(tmp_path) is None            # 개발 실행(버전 정보 없음)은 업데이트 안 함
    monkeypatch.setattr(updater, 'bundled_build', lambda: {'sha': 'a', 'deps': 'D1'})
    def boom(*a, **k):
        raise OSError('offline')
    monkeypatch.setattr(updater.urllib.request, 'urlopen', boom)
    assert updater.check_and_apply(tmp_path, log=lambda m: None) is None


def test_newer_full_install_is_not_overridden_by_old_code_update(tmp_path, monkeypatch):
    # 예전에 받아 둔 코드 업데이트(bbbbbbbb)가 남아 있는데, 사용자가 최신 전체 zip(cccccccc)을 새로 받아 실행한 경우
    old = tmp_path / 'app-update' / 'current'
    with zipfile.ZipFile(io.BytesIO(make_zip('bbbbbbbb1111', 'D1', 'old'))) as z:
        z.extractall(old)
    monkeypatch.setattr(updater, 'bundled_build', lambda: {'sha': 'cccccccc2222', 'deps': 'D1'})
    fake_net(monkeypatch, 'desktop-windows-cccccccc', make_zip('cccccccc2222', 'D1', 'latest'))
    logs = []
    assert updater.check_and_apply(tmp_path, log=logs.append) is None   # 설치본 코드를 그대로 쓴다
    assert not old.exists()
    assert any('정리' in m for m in logs)


@pytest.fixture
def https_update(tmp_path, monkeypatch):
    """진짜 TLS로 새 버전을 주는 로컬 서버. 반환 함수는 업데이트를 돌려 (받은 폴더가 생겼는지, 로그)를 준다."""
    servers = []

    def run(cert='localhost.pem', host='localhost'):
        blob = make_zip('bbbbbbbb1111', 'D1', 'new')

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = blob if self.path == '/u.zip' else json.dumps({'tag_name': 'desktop-windows-bbbbbbbb', 'assets': [
                    {'name': updater.ASSET, 'browser_download_url': f'https://{host}:{port}/u.zip'}]}).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        class Server(http.server.ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                pass   # 거부 테스트에서는 클라이언트가 연결을 끊는 게 정상

        server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_context.load_cert_chain(TLS / cert)
        server = Server(('127.0.0.1', 0), Handler)
        server.socket = server_context.wrap_socket(server.socket, server_side=True)
        port = server.server_address[1]
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        monkeypatch.setattr(updater, 'LATEST', f'https://{host}:{port}/releases/latest')
        logs = []
        meta = list(sys.meta_path)
        mods = {k: v for k, v in sys.modules.items() if k.split('.')[0] == 'studio'}
        try:
            root = updater.check_and_apply(tmp_path, log=logs.append)
        finally:
            sys.meta_path[:] = meta
            sys.modules.update(mods)
        return root is not None, logs

    monkeypatch.setattr(updater, 'bundled_build', lambda: {'sha': 'aaaaaaaa0000', 'deps': 'D1'})
    monkeypatch.setenv('NO_PROXY', '*')
    monkeypatch.setenv('no_proxy', '*')
    for name in ('SSL_CERT_FILE', 'SSL_CERT_DIR'):
        monkeypatch.delenv(name, raising=False)
    yield run
    for server in servers:
        server.shutdown()
        server.server_close()


def system_store(monkeypatch, load=lambda context: None):
    monkeypatch.setattr(ssl.SSLContext, 'load_default_certs', lambda self, purpose=None: load(self))


def broken_store(context):
    raise ssl.SSLError('[ASN1: NOT_ENOUGH_DATA] not enough data')


@pytest.mark.parametrize('store', [lambda context: None, broken_store], ids=['empty', 'broken'])
def test_update_works_with_bundled_ca_when_system_store_is_unusable(https_update, monkeypatch, store):
    # 루트 인증서가 부족하거나 저장소가 깨진 Windows: SSL_CERT_FILE 없이 앱에 든 묶음만으로 확인·내려받기가 된다
    system_store(monkeypatch, store)
    monkeypatch.setattr(certifi, 'where', lambda: str(TLS / 'ca.pem'))
    applied, logs = https_update()
    assert applied, logs


@pytest.mark.parametrize('bundle', [certifi.where(), str(TLS / 'missing.pem')], ids=['certifi', 'missing-bundle'])
def test_update_still_trusts_system_store(https_update, monkeypatch, bundle):
    # 회사 프록시·백신처럼 시스템 저장소에만 있는 인증서도 계속 신뢰한다(묶음 파일이 없어도)
    system_store(monkeypatch, lambda context: context.load_verify_locations(cafile=TLS / 'ca.pem'))
    monkeypatch.setattr(certifi, 'where', lambda: bundle)
    applied, logs = https_update()
    assert applied, logs


@pytest.mark.parametrize('store', [lambda context: None, broken_store], ids=['empty', 'broken'])
@pytest.mark.parametrize('trusted, cert, host', [
    (False, 'localhost.pem', 'localhost'),   # 모르는 기관이 서명
    (True, 'localhost.pem', '127.0.0.1'),    # 다른 주소용 인증서
    (True, 'expired.pem', 'localhost'),      # 기한 지남
], ids=['unknown-ca', 'wrong-host', 'expired'])
def test_bad_certificate_is_rejected(https_update, monkeypatch, tmp_path, store, trusted, cert, host):
    system_store(monkeypatch, store)
    if trusted:
        monkeypatch.setattr(certifi, 'where', lambda: str(TLS / 'ca.pem'))
    reasons = []
    real = updater.urllib.request.urlopen

    def spy(*a, **k):
        try:
            return real(*a, **k)
        except OSError as exc:
            reasons.append(getattr(exc, 'reason', exc))
            raise
    monkeypatch.setattr(updater.urllib.request, 'urlopen', spy)
    applied, logs = https_update(cert, host)
    assert not applied and any('건너뛰었어요' in m for m in logs)
    assert len(reasons) == 1 and isinstance(reasons[0], ssl.SSLCertVerificationError), reasons
    assert not (tmp_path / 'app-update' / 'current').exists()

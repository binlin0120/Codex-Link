"""Optional desktop-only balance source. No provider credentials are imported."""
import ctypes as ct
import http.client
import json
import os
import re
import tempfile
import threading
import time
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit


class Invalid(Exception):
    """Only fixed, user-facing messages may cross the desktop bridge."""


def protect(data, decrypt=False):
    # Windows current-user DPAPI, always noninteractive. Protect the whole record.
    class Blob(ct.Structure):
        _fields_ = [('size', ct.c_ulong), ('data', ct.c_void_p)]
    buf = ct.create_string_buffer(data)
    src, dst = Blob(len(data), ct.addressof(buf)), Blob()
    dll = ct.WinDLL('crypt32', use_last_error=True)
    op = dll.CryptUnprotectData if decrypt else dll.CryptProtectData
    op.argtypes = [ct.POINTER(Blob), ct.c_void_p, ct.c_void_p, ct.c_void_p,
                   ct.c_void_p, ct.c_ulong, ct.POINTER(Blob)]
    if not op(ct.byref(src), None, None, None, None, 1, ct.byref(dst)):
        raise OSError('DPAPI')
    try:
        return ct.string_at(dst.data, dst.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(dst.data))


def amount(value, divisor=1):
    if not re.fullmatch(r'-?[0-9]{1,18}(?:\.[0-9]{1,12})?', str(value)):
        raise Invalid('余额必须是数字，请检查字段路径和返回值。')
    number = Decimal(str(value)) / divisor
    text = format(number, '.8f').rstrip('0').rstrip('.')
    if number and text in ('0', '-0'):
        raise Invalid('余额精度超出显示范围，请调整单位。')
    return text if number else '0'


def validate(form):
    mode, unit = form.get('mode'), form.get('unit')
    if unit not in ('USD', 'CNY', '积分', '额度'):
        raise Invalid('请选择余额单位。')
    out = dict(mode=mode, unit=unit)
    if mode == 'manual':
        return dict(out, value=amount(form.get('value')))
    if mode != 'api':
        raise Invalid('请选择查询方式。')
    url, field, token = (form.get(k, '').strip() for k in ('url', 'field', 'token'))
    if not re.fullmatch(r'https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?/[a-zA-Z0-9_./~-]*', url) or len(url)>1024:
        raise Invalid('请填写 HTTPS 查询地址，不带账号、查询参数或片段。')
    parts = urlsplit(url)
    if not parts.hostname or parts.port == 0 or '..' in parts.path.split('/'):
        raise Invalid('请检查域名、端口和路径。')
    if not re.fullmatch(r'[\w-]{1,48}(?:\.[\w-]{1,48}){0,7}', field):
        raise Invalid('字段路径示例：data.balance。')
    if token and not re.fullmatch(r'[A-Za-z0-9._~+/-]+=*', token) or len(token)>2048:
        raise Invalid('请只填查询密钥，不要包含 Bearer 前缀。')
    divisor = str(form.get('divisor', '1'))
    if not re.fullmatch('[1-9][0-9]{0,11}', divisor):
        raise Invalid('换算除数应为正整数，默认填 1。')
    return dict(out, url=url, field=field, token=token, divisor=int(divisor))


def query(config):
    if config['mode'] == 'manual':
        return config['value']
    parts = urlsplit(config['url'])
    headers = {'Accept':'application/json', 'Cache-Control':'no-store'}
    if config['token']:
        headers['Authorization'] = 'Bearer ' + config['token']
    # No redirects, cookies, automatic authentication or phone-supplied parameters.
    conn = http.client.HTTPSConnection(parts.hostname, parts.port, timeout=5)
    try:
        conn.request('GET', parts.path, headers=headers)
        response = conn.getresponse()
        if response.status != 200:
            raise Invalid('接口未返回 HTTP 200，请核对地址和查询权限。')
        raw = response.read(65537)
        if len(raw)>65536:
            raise Invalid('响应超过 64 KiB，请使用精简的余额查询接口。')
        data = json.loads(raw, parse_float=Decimal)
        if not isinstance(data, dict) or data.get('success') is False or data.get('error'):
            raise Invalid('服务商未返回有效的余额结果。')
        for name in config['field'].split('.'):
            if not isinstance(data, dict) or name not in data:
                raise Invalid('没有找到余额字段，请核对 JSON 路径。')
            data = data[name]
        return amount(data, config['divisor'])
    finally:
        conn.close()


class RelayBalance:
    def __init__(self, path, owner):
        self.path, self.owner = path, owner
        self.lock = threading.Lock()
        self.changed = threading.Event()
        self.version = 0
        self.cache = None
        self.reading = False

    def clear(self):
        with self.lock:
            self.version += 1
            self.cache = None
            self.changed.set()
            self.path.unlink(missing_ok=True)

    def _load(self):
        if not self.path.is_file():return None
        record = json.loads(protect(self.path.read_bytes(), True))
        if record['owner'] != self.owner():return None
        return record

    def settings(self):
        # Private desktop settings form. Never repopulate a saved token.
        with self.lock:
            record = self._load()
            if not record:return {}
            out = record['config'].copy()
            out['hasToken'] = bool(out.pop('token', ''))
            return out

    @staticmethod
    def payload(config, value, stamp):
        return dict(relay=True, manual=config['mode']=='manual', amount=value,
                    unit=config['unit'], checked=stamp)

    def save(self, form):
        with self.lock:
            owner, version = self.owner(), self.version
        if not owner:raise Invalid('请先连接已配对的手机。')
        config = validate(form)
        value = query(config)  # Test before committing. Never reuse an old token.
        stamp = int(time.time())
        data = protect(json.dumps(dict(owner=owner,config=config,stamp=stamp)).encode())
        with self.lock:
            if self.version != version or owner != self.owner():
                raise Invalid('配对或设置已变更，未保存。')
            with tempfile.NamedTemporaryFile(dir=self.path.parent,delete=False) as f:
                tmp = Path(f.name)
                f.write(data)
            try:tmp.replace(self.path)
            finally:tmp.unlink(missing_ok=True)
            self.version += 1
            self.cache = (time.monotonic(), self.payload(config,value,stamp))
            self.changed.set()
        return value + ' ' + config['unit']

    def read(self):
        failure = {'unavailable':True, 'reason':'relayError'}
        try:
            with self.lock:
                record = self._load()
                if not record:return None
                if self.cache and time.monotonic()-self.cache[0]<30:return self.cache[1]
                if self.reading:return failure
                self.reading = True
                config, version = record['config'], self.version
            try:
                value = query(config)
                stamp = record['stamp'] if config['mode']=='manual' else int(time.time())
                payload = self.payload(config, value, stamp)
            except Exception:
                payload = failure
            finally:
                with self.lock:self.reading = False
            with self.lock:
                if version != self.version or record['owner'] != self.owner():return None
                self.cache = (time.monotonic(), payload)
                return payload
        except Exception:
            return failure

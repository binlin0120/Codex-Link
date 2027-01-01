"""Sign a release directory. The private DER key stays outside the source tree."""
import argparse
import base64
import hashlib
import json
import logging
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

import updater


def encode(data):
    return base64.b64encode(data).decode('ascii')


def describe(path):
    body = path.read_bytes()
    if not body:
        raise ValueError(f'Empty file {path.name}')
    return dict(size=len(body), sha256=encode(hashlib.sha256(body).digest()))


def sign(directory, key_bytes, notes):
    config = updater.CONFIG
    key = serialization.load_der_private_key(key_bytes, password=None)
    public = key.public_key().public_bytes(serialization.Encoding.DER,
                                            serialization.PublicFormat.SubjectPublicKeyInfo)
    if encode(public) != config['key']:
        raise ValueError('Signing key does not match release-config.json')
    data = dict(repo=config['repo'], version=config['version'], notes=notes,
                minProtocol=config['protocol'], android=describe(directory / 'CodexLink.apk'),
                windows=describe(directory / 'CodexLink-Setup.exe'))
    payload = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    signature = key.sign(payload, padding.PKCS1v15(), hashes.SHA256())
    envelope = json.dumps(dict(data=encode(payload), signature=encode(signature)))
    previous = dict(config, version='0.0.0')
    if updater.verify(envelope, previous, config['version']) != data:
        raise ValueError('Signature validation failed')
    (directory / 'release.json').write_text(envelope, encoding='utf8')
    return data


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    parser.add_argument('--key', type=Path, required=True)
    parser.add_argument('--notes', required=True)
    args = parser.parse_args()
    try:
        result = sign(args.directory, args.key.read_bytes(), args.notes)
        logging.info('Signed and verified %s', result['version'])
    except Exception:
        logging.exception('Release signing failed')
        raise

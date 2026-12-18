"""Portable archive of uploaded documents and images, independent of chat records."""
import hashlib
import json
import tempfile
import zipfile
from pathlib import Path

from fastapi import HTTPException

from ccode.office import FORMATS

EXTENSIONS = FORMATS | {'.png', '.jpg', '.jpeg', '.webp', '.bmp'}
MANIFEST = 'ccode-files.json'
MAX_BYTES = 512 * 1024**2


def create(infos):
    docs = [info for info in infos if Path(info.filename).suffix.lower() in EXTENSIONS]
    if not docs:
        raise HTTPException(404, '没有可备份的办公附件或图片。')
    if sum(doc.size for doc in docs) > MAX_BYTES or len(docs) > 5000:
        raise HTTPException(413, '单个附件备份最多 5000 项、512 MB。')
    with tempfile.NamedTemporaryFile(suffix='.zip', delete=False) as temp:
        path = Path(temp.name)
    try:
        with zipfile.ZipFile(path, 'w') as archive:
            records = []
            for i, info in enumerate(docs):
                member = f'documents/{i}/{Path(info.filename).name}'
                archive.write(info.file_path, member)
                records.append({'name': info.filename, 'sha256':info.sha256, 'member':member})
            archive.writestr(MANIFEST, json.dumps({'version':1,'files':records},ensure_ascii=False))
        return path
    except Exception:
        path.unlink(missing_ok=True)
        raise


def validate(stream, per_file_limit):
    """Read and verify the entire manifest before importing any file."""
    try:
        with zipfile.ZipFile(stream) as archive:
            if archive.getinfo(MANIFEST).file_size > 8 * 1024**2:
                raise ValueError()
            manifest = json.loads(archive.read(MANIFEST))
            records = manifest['files']
            if manifest['version'] != 1 or not isinstance(records,list) or not 1 <= len(records) <= 5000:
                raise ValueError()
            total = 0
            for i, record in enumerate(records):
                name = record['name']
                if not isinstance(name,str) or '/' in name or '\\' in name or Path(name).suffix.lower() not in EXTENSIONS:
                    raise ValueError()
                member = record['member']
                if member != f'documents/{i}/{name}':
                    raise ValueError()
                size = archive.getinfo(member).file_size
                total += size
                if size > per_file_limit or total > MAX_BYTES:
                    raise HTTPException(413, '备份中的附件过大。')
                if hashlib.sha256(archive.read(member)).hexdigest() != record['sha256']:
                    raise ValueError()
            return records
    except (KeyError, ValueError, TypeError, RuntimeError, zipfile.BadZipFile, OSError) as exc:
        raise HTTPException(400, '附件备份不完整或校验失败，未导入。') from exc

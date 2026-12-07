"""Hosted card images: validation, metadata stripping, device variants, storage.

Uploads are decoded with Pillow (anything Pillow can't decode as PNG, JPEG,
WebP or GIF is rejected), re-encoded without EXIF/XMP/text metadata, and stored
content-addressed by the SHA-256 of the *sanitised* bytes::

    MEDIA_ROOT/ab/abcdef…            sanitised original
    MEDIA_ROOT/ab/abcdef….device     ≤640x480 PNG/JPEG for the LÖVE client

Files are written once via an atomic rename and never modified afterwards, so
identical uploads share one file and backups can hard-link them.
"""
import hashlib
import io
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from flask import current_app
from PIL import Image, ImageOps, ImageSequence

FORMAT_MIME = {
    'PNG': 'image/png',
    'JPEG': 'image/jpeg',
    'WEBP': 'image/webp',
    'GIF': 'image/gif',
}
DEVICE_MAX_SIZE = (640, 480)
# Refuse decompression bombs well before Pillow's own (warning-only) limit.
MAX_PIXELS = 40_000_000
MAX_ANIMATION_PIXELS = 200_000_000  # summed over all frames
HASH_RE = re.compile(r'^[0-9a-f]{64}$')


class InvalidImage(ValueError):
    """The upload is not an acceptable image."""


@dataclass(frozen=True)
class ProcessedImage:
    data: bytes
    mime: str
    width: int
    height: int
    device_data: bytes
    device_mime: str
    device_width: int
    device_height: int

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


def _has_alpha(img: Image.Image) -> bool:
    return img.mode in ('RGBA', 'LA', 'PA') or (img.mode == 'P' and 'transparency' in img.info)


def _clean_static(img: Image.Image, fmt: str) -> tuple[bytes, Image.Image]:
    """Re-encode a single-frame image with no metadata except its ICC profile."""
    oriented = ImageOps.exif_transpose(img)  # bake in rotation before EXIF goes
    clean = oriented.copy()
    icc = img.info.get('icc_profile')
    transparency = oriented.info.get('transparency')
    clean.info = {}
    params: dict = {}
    if icc:
        params['icc_profile'] = icc
    if transparency is not None and fmt in ('PNG', 'GIF'):
        params['transparency'] = transparency

    if fmt == 'JPEG':
        if clean.mode not in ('RGB', 'L', 'CMYK'):
            clean = clean.convert('RGB')
        params.update(quality=90, optimize=True)
    elif fmt == 'WEBP':
        if clean.mode not in ('RGB', 'RGBA'):
            clean = clean.convert('RGBA' if _has_alpha(clean) else 'RGB')
        params.update(quality=90)
    elif fmt == 'GIF':
        params.pop('icc_profile', None)

    buf = io.BytesIO()
    clean.save(buf, format=fmt, **params)
    return buf.getvalue(), oriented


def _clean_animated(img: Image.Image, fmt: str) -> bytes:
    """Re-encode an animated GIF/WebP frame by frame, dropping metadata."""
    frames, durations = [], []
    total = 0
    for frame in ImageSequence.Iterator(img):
        total += frame.width * frame.height
        if total > MAX_ANIMATION_PIXELS:
            raise InvalidImage('Animation is too large.')
        durations.append(frame.info.get('duration', 100) or 100)
        rgba = frame.convert('RGBA')
        rgba.info = {}  # drop comments/XMP/EXIF carried over from the source
        frames.append(rgba)
    params = dict(save_all=True, append_images=frames[1:], duration=durations, loop=img.info.get('loop', 0))
    if fmt == 'GIF':
        params['disposal'] = 2
    else:
        params['quality'] = 90
    buf = io.BytesIO()
    frames[0].save(buf, format=fmt, **params)
    return buf.getvalue()


def _device_variant(oriented: Image.Image, fmt: str) -> tuple[bytes, str, int, int]:
    """Return a ≤640x480 still PNG/JPEG that LÖVE 11 can decode."""
    alpha = _has_alpha(oriented)
    frame = oriented.convert('RGBA' if alpha else 'RGB')
    frame.thumbnail(DEVICE_MAX_SIZE, Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    if not alpha and fmt in ('JPEG', 'WEBP'):
        frame.save(buf, format='JPEG', quality=85, optimize=True)
        mime = 'image/jpeg'
    else:
        frame.save(buf, format='PNG', optimize=True)
        mime = 'image/png'
    return buf.getvalue(), mime, frame.width, frame.height


def process_image(data: bytes) -> ProcessedImage:
    """Validate ``data`` by decoding it and return sanitised original + device variant.

    Raises InvalidImage for anything that isn't a decodable PNG/JPEG/WebP/GIF.
    """
    try:
        img = Image.open(io.BytesIO(data))
        fmt = img.format
        if fmt not in FORMAT_MIME:
            raise InvalidImage('Only PNG, JPEG, WebP and GIF images are supported.')
        if img.width * img.height > MAX_PIXELS:
            raise InvalidImage('Image dimensions are too large.')
        img.load()
        animated = getattr(img, 'is_animated', False) and getattr(img, 'n_frames', 1) > 1

        if animated:
            clean_bytes = _clean_animated(img, fmt)
            img.seek(0)
            oriented = img.convert('RGBA')
        else:
            clean_bytes, oriented = _clean_static(img, fmt)
        device = _device_variant(oriented, fmt)
        width, height = oriented.size
    except InvalidImage:
        raise
    except Exception as exc:  # any decoder failure means "not an image we accept"
        raise InvalidImage('The file could not be read as an image.') from exc

    return ProcessedImage(
        data=clean_bytes,
        mime=FORMAT_MIME[fmt],
        width=width,
        height=height,
        device_data=device[0],
        device_mime=device[1],
        device_width=device[2],
        device_height=device[3],
    )


def media_root() -> Path:
    return Path(current_app.config['MEDIA_ROOT'])


def media_path(sha256: str, variant: str | None = None) -> Path:
    if not HASH_RE.match(sha256):
        raise ValueError('invalid media hash')
    name = f'{sha256}.device' if variant == 'device' else sha256
    return media_root() / sha256[:2] / name


def _write_once(path: Path, data: bytes) -> None:
    """Atomically write ``data`` to ``path`` unless it already exists."""
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.upload-')
    try:
        with os.fdopen(fd, 'wb') as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        Path(tmp).replace(path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def store(processed: ProcessedImage) -> str:
    """Write both variants to disk (deduplicated) and return the content hash."""
    sha = processed.sha256
    _write_once(media_path(sha), processed.data)
    _write_once(media_path(sha, 'device'), processed.device_data)
    return sha

"""Speech-to-text (STT) providers for answering flashcards by voice.

Supports three modes, configured in ``instance/config.toml`` under ``[stt]``
(or via ``STT_*`` environment variables):

``onnx``
    Private, local CPU transcription via ``onnx-asr`` (defaulting to
    ``nemo-parakeet-tdt-0.6b-v3`` INT8) with ``PyAV`` decoding mobile
    ``audio/webm`` and ``audio/mp4`` clips in memory. Models are pre-downloaded
    to ``instance/models/`` via ``uv run calmcards stt pull``, kept in a
    bounded per-worker LRU cache, and pre-warmed when a practice session opens.
``browser``
    Client-side Web Speech API (``SpeechRecognition``). Uses zero server RAM or
    disk, switching ``recognition.lang`` per card tag.
``fake``
    Offline deterministic transcriber for tests and local demos.

Per-tag overrides under ``[stt.tags.<tag>]`` select a different language hint
or ONNX model based on the tags attached to the card being practiced.
"""
import io
import re
import threading
from collections import OrderedDict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flask import current_app

from src.settings import STTSettings, effective_stt_settings

DEFAULT_MAX_AUDIO_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_AUDIO_SECONDS = 30.0
FAKE_PREFIX = b'FAKE_STT:'
TARGET_SAMPLE_RATE = 16_000


class STTError(Exception):
    """The audio recording could not be decoded or transcribed."""


@dataclass(frozen=True)
class STTTarget:
    model: str
    quantization: str | None
    language: str


@dataclass(frozen=True)
class Transcription:
    text: str
    model: str | None = None
    language: str | None = None


@dataclass(frozen=True)
class ModelStatus:
    model: str
    quantization: str | None
    path: Path
    ready: bool


class Transcriber:
    """Interface: transcribe a short recorded answer clip to text."""

    provider_name = 'unknown'

    def transcribe(self, audio_bytes: bytes, *, tags: Sequence[str] = (), reverse: bool = False) -> Transcription:  # pragma: no cover
        raise NotImplementedError


def iso_language_code(language: str) -> str:
    """Extract a 2/3-letter primary language subtag (``'es-ES'`` -> ``'es'``)."""
    cleaned = (language or '').strip()
    if not cleaned:
        return ''
    return re.split(r'[-_]', cleaned, maxsplit=1)[0].lower()


def resolve_target(settings: STTSettings, tags: Iterable[str] = (), *, reverse: bool = False) -> STTTarget:
    """Resolve the model, quantization and language for a card's tags and direction."""
    card_tags = {str(t).strip().lower() for t in (tags or ()) if str(t).strip()}

    for tag_name, tag_cfg in settings.tags.items():
        if tag_name not in card_tags:
            continue
        model = tag_cfg.reverse_model if reverse and tag_cfg.reverse_model else (tag_cfg.model or settings.model)
        quantization = (
            tag_cfg.quantization
            if 'quantization' in tag_cfg.model_fields_set
            else settings.quantization
        )
        if reverse:
            language = tag_cfg.reverse_language or settings.reverse_language or tag_cfg.language or settings.language
        else:
            language = tag_cfg.language or settings.language
        return STTTarget(model=model, quantization=quantization, language=language)

    language = (settings.reverse_language or settings.language) if reverse else settings.language
    return STTTarget(model=settings.model, quantization=settings.quantization, language=language)


def is_explicit_model_path(model: str) -> bool:
    return model.startswith(('./', '../', '/'))


def model_dir_for(models_dir: Path, model: str) -> Path:
    """Directory on disk holding a given ``onnx-asr`` model."""
    if is_explicit_model_path(model):
        return Path(model).expanduser().resolve()
    base = models_dir.expanduser().resolve()
    slug = re.sub(r'[^A-Za-z0-9._-]+', '--', model).strip('-')
    if not slug or slug in {'.', '..'}:
        raise STTError(f'Invalid STT model name: {model!r}')
    target = (base / slug).resolve()
    if target.parent != base:
        raise STTError(f'Invalid STT model name: {model!r}')
    return target


def is_onnx_model_ready(model: str, quantization: str | None, models_dir: Path) -> bool:
    """Return True if all ONNX files for ``(model, quantization)`` exist locally."""
    from onnx_asr.model_specs import create_asr_resolver  # noqa: PLC0415
    from onnx_asr.utils import ModelLoadingError  # noqa: PLC0415

    try:
        target_dir = model_dir_for(models_dir, model)
        if not target_dir.is_dir():
            return False
        if is_explicit_model_path(model):
            resolver = create_asr_resolver(str(target_dir), offline=True)
        else:
            resolver = create_asr_resolver(model, local_dir=target_dir, offline=True)
        resolver.resolve_model(quantization=quantization)
        return True
    except (FileNotFoundError, ModelLoadingError, OSError, STTError, ValueError):
        return False


def configured_onnx_targets(settings: STTSettings) -> list[tuple[str, str | None]]:
    """Every unique ``(model, quantization)`` referenced by ``[stt]`` and ``[stt.tags.*]``."""
    seen: list[tuple[str, str | None]] = []

    def _add(model: str, quantization: str | None) -> None:
        item = (model, quantization)
        if item not in seen:
            seen.append(item)

    _add(settings.model, settings.quantization)
    for tag_cfg in settings.tags.values():
        q = tag_cfg.quantization if 'quantization' in tag_cfg.model_fields_set else settings.quantization
        _add(tag_cfg.model or settings.model, q)
        if tag_cfg.reverse_model:
            _add(tag_cfg.reverse_model, q)
    return seen


def stt_model_statuses(settings: STTSettings) -> list[ModelStatus]:
    """Inspect local readiness for every configured ONNX model."""
    models_dir = settings.resolved_models_dir
    statuses: list[ModelStatus] = []
    for model, quantization in configured_onnx_targets(settings):
        path = model_dir_for(models_dir, model)
        ready = is_onnx_model_ready(model, quantization, models_dir)
        statuses.append(ModelStatus(model=model, quantization=quantization, path=path, ready=ready))
    return statuses


def pull_stt_models(settings: STTSettings) -> list[ModelStatus]:
    """Download every configured ONNX model into ``settings.resolved_models_dir``."""
    from onnx_asr.model_specs import create_asr_resolver  # noqa: PLC0415
    from onnx_asr.utils import ModelLoadingError  # noqa: PLC0415

    models_dir = settings.resolved_models_dir
    models_dir.mkdir(parents=True, exist_ok=True)

    pulled: list[ModelStatus] = []
    for model, quantization in configured_onnx_targets(settings):
        target_dir = model_dir_for(models_dir, model)
        try:
            if is_explicit_model_path(model):
                resolver = create_asr_resolver(str(target_dir), offline=True)
            else:
                target_dir.mkdir(parents=True, exist_ok=True)
                resolver = create_asr_resolver(model, local_dir=target_dir, offline=False)
            resolver.resolve_model(quantization=quantization)
        except (FileNotFoundError, ModelLoadingError, OSError, ValueError) as exc:
            raise STTError(f'Failed to pull STT model {model!r}: {exc}') from exc
        pulled.append(ModelStatus(model=model, quantization=quantization, path=target_dir, ready=True))
    return pulled


# ---------- Audio container decoding (WebM/Opus, MP4/AAC, Ogg, WAV) ----------


def decode_audio_16k_mono(data: bytes, *, max_seconds: float = DEFAULT_MAX_AUDIO_SECONDS):
    """Decode an uploaded audio container in memory to a 16 kHz mono ``float32`` waveform."""
    if not data:
        raise STTError('No audio recorded.')

    import av  # noqa: PLC0415
    import numpy as np  # noqa: PLC0415

    max_samples = int(max_seconds * TARGET_SAMPLE_RATE)
    chunks: list[np.ndarray] = []
    total_samples = 0

    try:
        with av.open(io.BytesIO(data)) as container:
            audio_streams = [s for s in container.streams if s.type == 'audio']
            if not audio_streams:
                raise STTError('Recording contains no audio track.')
            resampler = av.AudioResampler(format='fltp', layout='mono', rate=TARGET_SAMPLE_RATE)
            for frame in container.decode(audio_streams[0]):
                for out_frame in resampler.resample(frame):
                    arr = out_frame.to_ndarray()[0]
                    total_samples += int(arr.shape[0])
                    if total_samples > max_samples:
                        raise STTError(f'Recording is longer than {int(max_seconds)} seconds.')
                    chunks.append(arr)
            for out_frame in resampler.resample(None):
                arr = out_frame.to_ndarray()[0]
                total_samples += int(arr.shape[0])
                if total_samples > max_samples:
                    raise STTError(f'Recording is longer than {int(max_seconds)} seconds.')
                chunks.append(arr)
    except STTError:
        raise
    except (av.FFmpegError, OSError, ValueError) as exc:
        raise STTError('Could not decode audio recording.') from exc

    if not chunks or total_samples == 0:
        raise STTError('Recording is empty.')

    waveform = np.concatenate(chunks).astype(np.float32, copy=False)
    return waveform


# ---------- ONNX Runtime LRU cache & provider ----------


class _ModelEntry:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.adapter: Any = None


class _OnnxModelCache:
    """Thread-safe per-worker LRU cache of loaded ``onnx-asr`` adapters."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._entries: OrderedDict[tuple[str, str, str, int], _ModelEntry] = OrderedDict()

    def clear(self) -> None:
        with self._guard:
            self._entries.clear()

    def loaded_keys(self) -> list[tuple[str, str, str, int]]:
        with self._guard:
            return [k for k, entry in self._entries.items() if entry.adapter is not None]

    def get_or_load(self, *, model: str, quantization: str | None, models_dir: Path,
                    threads: int, max_models: int) -> tuple[_ModelEntry, Any]:
        if not is_onnx_model_ready(model, quantization, models_dir):
            raise STTError(f"STT model {model!r} is not downloaded. Run 'uv run calmcards stt pull' on the server.")

        target_dir = model_dir_for(models_dir, model)
        key = (str(target_dir), model, quantization or '', threads)

        with self._guard:
            entry = self._entries.get(key)
            if entry is not None:
                self._entries.move_to_end(key)
            else:
                while len(self._entries) >= max(1, max_models):
                    self._entries.popitem(last=False)
                entry = _ModelEntry()
                self._entries[key] = entry

        with entry.lock:
            if entry.adapter is None:
                entry.adapter = _load_onnx_adapter(
                    model=model,
                    target_dir=target_dir,
                    quantization=quantization,
                    threads=threads,
                )
            return entry, entry.adapter


def _load_onnx_adapter(*, model: str, target_dir: Path, quantization: str | None, threads: int):
    import onnx_asr  # noqa: PLC0415
    import onnxruntime as ort  # noqa: PLC0415
    from onnx_asr.utils import ModelLoadingError  # noqa: PLC0415

    sess_options = ort.SessionOptions()
    sess_options.intra_op_num_threads = threads
    sess_options.inter_op_num_threads = 1

    try:
        if is_explicit_model_path(model):
            return onnx_asr.load_model(
                str(target_dir),
                quantization=quantization,
                sess_options=sess_options,
                providers=['CPUExecutionProvider'],
            )
        return onnx_asr.load_model(
            model,
            path=target_dir,
            quantization=quantization,
            sess_options=sess_options,
            providers=['CPUExecutionProvider'],
        )
    except (FileNotFoundError, ModelLoadingError, OSError, ValueError) as exc:
        raise STTError(f'Could not load STT model {model!r}: {exc}') from exc


_MODEL_CACHE = _OnnxModelCache()


class OnnxTranscriber(Transcriber):
    """Local CPU speech-to-text backed by ``onnx-asr`` and ``PyAV``."""

    provider_name = 'onnx'

    def __init__(self, settings: STTSettings, *, max_seconds: float = DEFAULT_MAX_AUDIO_SECONDS,
                 cache: _OnnxModelCache = _MODEL_CACHE) -> None:
        self.settings = settings
        self.max_seconds = max_seconds
        self.cache = cache

    def warm_targets(self, tag_sets: Iterable[Sequence[str]], *, include_reverse: bool = False) -> list[str]:
        """Load models needed for ``tag_sets`` into the LRU cache (up to ``max_loaded_models``)."""
        models_dir = self.settings.resolved_models_dir
        directions = (False, True) if include_reverse else (False,)
        needed: list[tuple[str, str | None]] = []
        for tags in tag_sets:
            for rev in directions:
                target = resolve_target(self.settings, tags, reverse=rev)
                pair = (target.model, target.quantization)
                if pair not in needed:
                    needed.append(pair)
                if len(needed) >= self.settings.max_loaded_models:
                    break
            if len(needed) >= self.settings.max_loaded_models:
                break

        if not needed:
            needed.append((self.settings.model, self.settings.quantization))

        warmed: list[str] = []
        for model, quantization in needed[:self.settings.max_loaded_models]:
            if not is_onnx_model_ready(model, quantization, models_dir):
                continue
            self.cache.get_or_load(
                model=model,
                quantization=quantization,
                models_dir=models_dir,
                threads=self.settings.threads,
                max_models=self.settings.max_loaded_models,
            )
            warmed.append(model)
        return warmed

    def transcribe(self, audio_bytes: bytes, *, tags: Sequence[str] = (), reverse: bool = False) -> Transcription:
        from onnx_asr.utils import AudioLoadingError, LanguageNotSupportedError  # noqa: PLC0415

        waveform = decode_audio_16k_mono(audio_bytes, max_seconds=self.max_seconds)
        target = resolve_target(self.settings, tags, reverse=reverse)
        entry, adapter = self.cache.get_or_load(
            model=target.model,
            quantization=target.quantization,
            models_dir=self.settings.resolved_models_dir,
            threads=self.settings.threads,
            max_models=self.settings.max_loaded_models,
        )
        lang_code = iso_language_code(target.language)

        with entry.lock:
            try:
                if lang_code:
                    try:
                        text = adapter.recognize(waveform, sample_rate=TARGET_SAMPLE_RATE, language=lang_code)
                    except (LanguageNotSupportedError, TypeError):
                        text = adapter.recognize(waveform, sample_rate=TARGET_SAMPLE_RATE)
                else:
                    text = adapter.recognize(waveform, sample_rate=TARGET_SAMPLE_RATE)
            except AudioLoadingError as exc:
                raise STTError('Could not transcribe audio recording.') from exc
            except Exception as exc:  # pragma: no cover - defensive runtime guard
                raise STTError(f'Transcription failed: {exc.__class__.__name__}') from exc

        return Transcription(
            text=str(text or '').strip(),
            model=target.model,
            language=target.language or None,
        )


# ---------- Fake transcriber (tests, demos, offline) ----------


class FakeTranscriber(Transcriber):
    """Offline stand-in that never loads ONNX models.

    Payloads prefixed with ``b"FAKE_STT:<text>"`` return ``<text>`` directly so
    Playwright and route tests can drive specific transcripts; any other bytes
    are decoded through ``PyAV`` to verify container handling and return
    ``fallback_text``.
    """

    provider_name = 'fake'

    def __init__(self, settings: STTSettings, *, fallback_text: str = 'fake transcript',
                 max_seconds: float = DEFAULT_MAX_AUDIO_SECONDS) -> None:
        self.settings = settings
        self.fallback_text = fallback_text
        self.max_seconds = max_seconds

    def transcribe(self, audio_bytes: bytes, *, tags: Sequence[str] = (), reverse: bool = False) -> Transcription:
        if not audio_bytes:
            raise STTError('No audio recorded.')
        target = resolve_target(self.settings, tags, reverse=reverse)
        if audio_bytes.startswith(FAKE_PREFIX):
            text = audio_bytes[len(FAKE_PREFIX):].decode('utf-8', errors='replace').strip()
            return Transcription(text=text, model=f'fake:{target.model}', language=target.language)
        decode_audio_16k_mono(audio_bytes, max_seconds=self.max_seconds)
        return Transcription(text=self.fallback_text, model=f'fake:{target.model}', language=target.language)


# ---------- Configuration & session warm-up ----------


def _make_onnx(settings: STTSettings, config: Mapping[str, Any]) -> OnnxTranscriber | None:
    if not is_onnx_model_ready(settings.model, settings.quantization, settings.resolved_models_dir):
        return None
    max_seconds = float(config.get('STT_MAX_DURATION_SECONDS') or DEFAULT_MAX_AUDIO_SECONDS)
    return OnnxTranscriber(settings, max_seconds=max_seconds)


def _make_fake(settings: STTSettings, config: Mapping[str, Any]) -> FakeTranscriber:
    fallback = str(config.get('STT_FAKE_TRANSCRIPT') or 'fake transcript')
    max_seconds = float(config.get('STT_MAX_DURATION_SECONDS') or DEFAULT_MAX_AUDIO_SECONDS)
    return FakeTranscriber(settings, fallback_text=fallback, max_seconds=max_seconds)


_SERVER_PROVIDERS = {
    'onnx': _make_onnx,
    'fake': _make_fake,
}


def transcriber_from_config(config: Mapping[str, Any]) -> Transcriber | None:
    """Return the configured server-side ``Transcriber``, or ``None``."""
    settings = effective_stt_settings(config)
    factory = _SERVER_PROVIDERS.get(settings.provider)
    return factory(settings, config) if factory else None


def get_transcriber() -> Transcriber | None:
    return transcriber_from_config(current_app.config)


def client_stt_config(config: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """Describe voice input support for the browser practice session, or ``None`` when off."""
    cfg = current_app.config if config is None else config
    settings = effective_stt_settings(cfg)
    if settings.provider == 'browser':
        return {
            'mode': 'browser',
            'language': settings.language,
            'reverseLanguage': settings.reverse_language,
            'tags': [
                {
                    'tag': tag,
                    'language': tag_cfg.language or settings.language,
                    'reverseLanguage': tag_cfg.reverse_language or settings.reverse_language,
                }
                for tag, tag_cfg in settings.tags.items()
            ],
        }
    if transcriber_from_config(cfg) is not None:
        return {'mode': 'server'}
    return None


def stt_available(config: Mapping[str, Any] | None = None) -> bool:
    return client_stt_config(config) is not None


def warm_stt_in_background(config: Mapping[str, Any], tag_sets: Sequence[Sequence[str]],
                           *, include_reverse: bool = False) -> None:
    """Spawn a background thread to pre-load ONNX models needed for an active session."""
    transcriber = transcriber_from_config(config)
    if not isinstance(transcriber, OnnxTranscriber):
        return
    snapshot_tags = [tuple(tags) for tags in tag_sets]
    if config.get('STT_WARM_SYNC'):
        transcriber.warm_targets(snapshot_tags, include_reverse=include_reverse)
        return
    threading.Thread(
        target=_safe_warm,
        args=(transcriber, snapshot_tags, include_reverse),
        daemon=True,
        name='calmcards-stt-warm',
    ).start()


def _safe_warm(transcriber: OnnxTranscriber, tag_sets: Sequence[Sequence[str]], include_reverse: bool) -> None:
    try:
        transcriber.warm_targets(tag_sets, include_reverse=include_reverse)
    except STTError:
        return

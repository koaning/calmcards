"""Structured configuration loaded from ``instance/config.toml`` and environment variables.

CalmCards accepts settings from ``.env`` / environment variables (via Flask's
``app.config``) and from an optional TOML file at ``instance/config.toml``
(override with ``CALMCARDS_CONFIG``). Secrets such as ``SECRET_KEY`` and
``JUDGE_API_KEY`` typically stay in ``.env``; structured provider options such
as ``[judge]``, ``[stt]`` and per-tag ``[stt.tags.<tag>]`` overrides live
cleanly in ``instance/config.toml``, which ``scripts/deploy.sh`` preserves
across deploys.

Explicit non-empty values in ``app.config`` (from ``.env`` or test fixtures)
take precedence over ``config.toml``.
"""
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / 'instance' / 'config.toml'
DEFAULT_MODELS_DIR = PROJECT_ROOT / 'instance' / 'models'


class SettingsError(ValueError):
    """``config.toml`` could not be parsed or failed validation."""


class JudgeSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')

    provider: str = ''
    api_key: str = ''
    base_url: str = ''
    model: str = ''
    timeout: float | None = Field(default=None, gt=0)
    log_path: str = ''

    @field_validator('provider', mode='before')
    @classmethod
    def _clean_provider(cls, value: Any) -> str:
        return str(value or '').strip().lower()

    @field_validator('api_key', 'base_url', 'model', 'log_path', mode='before')
    @classmethod
    def _clean_str(cls, value: Any) -> str:
        return str(value or '').strip()


class STTTagSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')

    model: str = ''
    reverse_model: str = ''
    quantization: str | None = None
    language: str = ''
    reverse_language: str = ''

    @field_validator('model', 'reverse_model', 'language', 'reverse_language', mode='before')
    @classmethod
    def _clean_str(cls, value: Any) -> str:
        return str(value or '').strip()

    @field_validator('quantization', mode='before')
    @classmethod
    def _clean_quantization(cls, value: Any) -> str | None:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None


DEFAULT_STT_MODEL = 'nemo-parakeet-tdt-0.6b-v3'
DEFAULT_STT_LANGUAGE = 'en-US'


class STTSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')

    provider: str = ''
    model: str = DEFAULT_STT_MODEL
    quantization: str | None = 'int8'
    language: str = DEFAULT_STT_LANGUAGE
    reverse_language: str = ''
    models_dir: str = ''
    max_loaded_models: int = Field(default=2, ge=1, le=16)
    threads: int = Field(default=2, ge=1, le=32)
    tags: dict[str, STTTagSettings] = Field(default_factory=dict)

    @field_validator('provider', mode='before')
    @classmethod
    def _clean_provider(cls, value: Any) -> str:
        return str(value or '').strip().lower()

    @field_validator('model', mode='before')
    @classmethod
    def _clean_model(cls, value: Any) -> str:
        cleaned = str(value or '').strip()
        return cleaned or DEFAULT_STT_MODEL

    @field_validator('language', mode='before')
    @classmethod
    def _clean_language(cls, value: Any) -> str:
        cleaned = str(value or '').strip()
        return cleaned or DEFAULT_STT_LANGUAGE

    @field_validator('reverse_language', 'models_dir', mode='before')
    @classmethod
    def _clean_optional_str(cls, value: Any) -> str:
        return str(value or '').strip()

    @field_validator('quantization', mode='before')
    @classmethod
    def _clean_quantization(cls, value: Any) -> str | None:
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None

    @field_validator('tags', mode='before')
    @classmethod
    def _normalize_tag_keys(cls, value: Any) -> dict[str, Any]:
        if not value:
            return {}
        if not isinstance(value, Mapping):
            raise TypeError('tags must be a table mapping tag names to settings')
        normalized: dict[str, Any] = {}
        for raw_key, raw_cfg in value.items():
            tag = str(raw_key).strip().lower()
            if tag:
                normalized[tag] = raw_cfg if raw_cfg is not None else {}
        return normalized

    @property
    def resolved_models_dir(self) -> Path:
        if not self.models_dir:
            return DEFAULT_MODELS_DIR
        path = Path(self.models_dir).expanduser()
        return path if path.is_absolute() else (PROJECT_ROOT / path)


class SettingsFile(BaseModel):
    # Ignore unknown top-level sections (e.g. a future [tts] block) while
    # validating known sections strictly.
    model_config = ConfigDict(extra='ignore')

    judge: JudgeSettings = Field(default_factory=JudgeSettings)
    stt: STTSettings = Field(default_factory=STTSettings)


# Cache parsed TOML files by (resolved_path, mtime_ns) so per-request checks
# don't re-parse unchanged files while edits on disk take effect immediately.
_FILE_CACHE: dict[Path, tuple[int, SettingsFile]] = {}


def load_settings_file(path: str | Path | None, *, explicit: bool = False) -> SettingsFile:
    """Load and validate a TOML settings file, or return defaults when absent."""
    if not path:
        return SettingsFile()
    file_path = Path(path).expanduser()
    if not file_path.is_absolute():
        file_path = PROJECT_ROOT / file_path
    resolved = file_path.resolve()

    if not resolved.is_file():
        if explicit:
            raise SettingsError(f'Configuration file not found: {resolved}')
        return SettingsFile()

    mtime_ns = resolved.stat().st_mtime_ns
    cached = _FILE_CACHE.get(resolved)
    if cached is not None and cached[0] == mtime_ns:
        return cached[1]

    try:
        raw = tomllib.loads(resolved.read_text(encoding='utf-8'))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise SettingsError(f'Invalid TOML in {resolved}: {exc}') from exc

    try:
        parsed = SettingsFile.model_validate(raw)
    except ValidationError as exc:
        raise SettingsError(f'Invalid settings in {resolved}: {exc}') from exc

    _FILE_CACHE[resolved] = (mtime_ns, parsed)
    return parsed


def settings_from_config(config: Mapping[str, Any]) -> SettingsFile:
    """Return the ``SettingsFile`` referenced by ``config`` (if any)."""
    raw_path = str(config.get('CALMCARDS_CONFIG') or '').strip()
    if not raw_path:
        return SettingsFile()
    explicit = bool(config.get('CALMCARDS_CONFIG_EXPLICIT'))
    if not explicit:
        candidate = Path(raw_path).expanduser()
        if not candidate.is_absolute():
            candidate = PROJECT_ROOT / candidate
        explicit = candidate.resolve() != DEFAULT_CONFIG_PATH.resolve()
    return load_settings_file(raw_path, explicit=explicit)


def effective_judge_settings(config: Mapping[str, Any]) -> JudgeSettings:
    """Merge ``[judge]`` from ``config.toml`` with ``JUDGE_*`` overrides."""
    base = settings_from_config(config).judge
    provider = str(config.get('JUDGE_PROVIDER') or '').strip().lower() or base.provider
    api_key = str(config.get('JUDGE_API_KEY') or '').strip() or base.api_key
    base_url = str(config.get('JUDGE_BASE_URL') or '').strip() or base.base_url
    model = str(config.get('JUDGE_MODEL') or '').strip() or base.model
    log_path = str(config.get('JUDGE_LOG_PATH') or '').strip() or base.log_path

    raw_timeout = config.get('JUDGE_TIMEOUT')
    if raw_timeout not in (None, ''):
        timeout: float | None = float(raw_timeout)
    else:
        timeout = base.timeout

    return JudgeSettings(
        provider=provider,
        api_key=api_key,
        base_url=base_url,
        model=model,
        timeout=timeout,
        log_path=log_path,
    )


def effective_stt_settings(config: Mapping[str, Any]) -> STTSettings:
    """Merge ``[stt]`` from ``config.toml`` with ``STT_*`` overrides."""
    base = settings_from_config(config).stt
    data = base.model_dump()

    provider = str(config.get('STT_PROVIDER') or '').strip().lower()
    if provider:
        data['provider'] = provider

    model = str(config.get('STT_MODEL') or '').strip()
    if model:
        data['model'] = model

    if 'STT_QUANTIZATION' in config and config.get('STT_QUANTIZATION') is not None:
        raw_q = str(config.get('STT_QUANTIZATION')).strip()
        if raw_q or config.get('STT_QUANTIZATION_EXPLICIT'):
            data['quantization'] = None if raw_q.lower() in ('none', 'fp32') else (raw_q or None)

    language = str(config.get('STT_LANGUAGE') or '').strip()
    if language:
        data['language'] = language

    reverse_language = str(config.get('STT_REVERSE_LANGUAGE') or '').strip()
    if reverse_language:
        data['reverse_language'] = reverse_language

    models_dir = str(config.get('STT_MODELS_DIR') or '').strip()
    if models_dir:
        data['models_dir'] = models_dir

    if config.get('STT_MAX_LOADED_MODELS') not in (None, ''):
        data['max_loaded_models'] = int(config['STT_MAX_LOADED_MODELS'])

    if config.get('STT_THREADS') not in (None, ''):
        data['threads'] = int(config['STT_THREADS'])

    if config.get('STT_TAGS') is not None:
        data['tags'] = config['STT_TAGS']

    return STTSettings.model_validate(data)

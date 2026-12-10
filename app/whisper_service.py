"""Whisper transcription with a local faster-whisper backend and API fallback."""

from __future__ import annotations

import os
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Optional


_LOCAL_MODELS: dict[tuple[str, str, str], Any] = {}


class WhisperError(RuntimeError):
    """Raised when audio cannot be transcribed or the response is invalid."""


@dataclass(frozen=True)
class TranscriptSegment:
    start: float
    end: float
    text: str

    def public(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class TranscriptResult:
    text: str
    segments: tuple[TranscriptSegment, ...]
    language: Optional[str] = None

    def public(self) -> dict:
        return {
            "text": self.text,
            "language": self.language,
            "segments": [segment.public() for segment in self.segments],
        }


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _field(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def normalize_transcription(response: Any) -> TranscriptResult:
    """Normalize OpenAI SDK objects and dict-shaped test responses."""
    raw_segments = _field(response, "segments", []) or []
    segments = []
    for item in raw_segments:
        text = str(_field(item, "text", "") or "").strip()
        if not text:
            continue
        start = _number(_field(item, "start", 0.0))
        end = _number(_field(item, "end", start))
        segments.append(TranscriptSegment(max(0.0, start), max(start, end), text))
    text = str(_field(response, "text", "") or "").strip()
    if not text and segments:
        text = " ".join(segment.text for segment in segments)
    if not text:
        raise WhisperError("Whisper 返回了空转写结果")
    return TranscriptResult(text=text, segments=tuple(segments), language=_field(response, "language"))


def format_timestamp(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, milliseconds = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{milliseconds:03d}"


def transcript_content(result: TranscriptResult) -> str:
    """Create source-citable text while retaining exact segment boundaries."""
    if not result.segments:
        return f"[Audio 转写]\n{result.text}"
    lines = ["[Audio 转写]", ""]
    for segment in result.segments:
        lines.append(
            f"[Audio {format_timestamp(segment.start)} - {format_timestamp(segment.end)}]"
        )
        lines.append(segment.text)
        lines.append("")
    return "\n".join(lines).strip()


class WhisperService:
    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None,
                 model: Optional[str] = None, client: Any = None, backend: Optional[str] = None,
                 device: Optional[str] = None, compute_type: Optional[str] = None,
                 local_model: Any = None) -> None:
        selected_backend = backend if backend is not None else os.getenv("KEXU_WHISPER_BACKEND", "")
        if not selected_backend:
            selected_backend = "api" if client is not None else "local"
        self.backend = selected_backend.strip().lower()
        self.api_key = (api_key if api_key is not None else os.getenv("KEXU_WHISPER_API_KEY", "")).strip()
        self.base_url = (base_url if base_url is not None else os.getenv("KEXU_WHISPER_BASE_URL", "https://api.openai.com/v1")).strip()
        configured_model = (model if model is not None else os.getenv("KEXU_WHISPER_MODEL", "large-v3")).strip()
        # Prefer models bundled with this checkout so local transcription does
        # not depend on a Hugging Face download or a cache from another machine.
        model_root = Path(__file__).resolve().parents[1] / "storage" / "models"
        bundled_models = {
            "large-v3": model_root / "faster-whisper-large-v3",
            "small": model_root / "faster-whisper-small",
            "base": model_root / "faster-whisper-small",
        }
        bundled_model = bundled_models.get(configured_model)
        if self.backend != "api" and bundled_model and bundled_model.is_dir():
            configured_model = str(bundled_model)
        self.model = configured_model
        self.device = (device if device is not None else os.getenv("KEXU_WHISPER_DEVICE", "cpu")).strip()
        self.compute_type = (compute_type if compute_type is not None else os.getenv("KEXU_WHISPER_COMPUTE_TYPE", "int8")).strip()
        self.language = os.getenv("KEXU_WHISPER_LANGUAGE", "zh").strip() or "zh"
        self._client = client
        self._local_model = local_model

    @property
    def configured(self) -> bool:
        # Local mode needs no secret; dependency/model loading is deferred until
        # the first transcription so health checks stay cheap.
        return self.backend != "api" or bool(self.api_key or self._client)

    def _get_local_model(self) -> Any:
        if self._local_model is not None:
            return self._local_model
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise WhisperError("未安装 faster-whisper，请先安装项目依赖") from exc
        key = (self.model, self.device, self.compute_type)
        if key not in _LOCAL_MODELS:
            try:
                _LOCAL_MODELS[key] = WhisperModel(self.model, device=self.device, compute_type=self.compute_type)
            except Exception as exc:
                raise WhisperError(f"本地 Whisper 模型加载失败：{exc}") from exc
        self._local_model = _LOCAL_MODELS[key]
        return self._local_model

    def _transcribe_local(self, audio_path: Path, language: Optional[str],
                          initial_prompt: Optional[str]) -> TranscriptResult:
        kwargs = {
            "vad_filter": True,
            "beam_size": 8,
            "best_of": 5,
            "temperature": 0.0,
            "condition_on_previous_text": True,
            "initial_prompt": (initial_prompt or
                "这是一段中文课堂录音，请使用简体中文准确转写专业术语，不要改写或概括。"),
        }
        kwargs["language"] = language or self.language
        try:
            segments, info = self._get_local_model().transcribe(str(audio_path), **kwargs)
            normalized = [{"start": item.start, "end": item.end, "text": item.text} for item in segments]
            return normalize_transcription({"segments": normalized, "language": getattr(info, "language", None)})
        except WhisperError:
            raise
        except Exception as exc:
            raise WhisperError(f"本地 Whisper 转写失败：{exc}") from exc

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self.api_key:
            raise WhisperError("未配置 Whisper API Key")
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise WhisperError("服务端未安装 openai，无法调用 Whisper") from exc
        self._client = OpenAI(api_key=self.api_key, base_url=self.base_url or None)
        return self._client

    def transcribe(self, audio_path: Path, language: Optional[str] = None,
                   initial_prompt: Optional[str] = None) -> TranscriptResult:
        if not audio_path.is_file():
            raise WhisperError("录音文件不存在")
        if self.backend != "api":
            return self._transcribe_local(audio_path, language, initial_prompt)
        kwargs = {"model": self.model, "response_format": "verbose_json",
                  "timestamp_granularities": ["segment"]}
        kwargs["language"] = language or self.language
        if initial_prompt and initial_prompt.strip():
            kwargs["prompt"] = initial_prompt.strip()[:900]
        try:
            with audio_path.open("rb") as audio:
                response = self._get_client().audio.transcriptions.create(file=audio, **kwargs)
        except WhisperError:
            raise
        except Exception as exc:
            raise WhisperError(f"Whisper 转写失败：{exc}") from exc
        return normalize_transcription(response)


def whisper_status() -> dict:
    service = WhisperService()
    return {"configured": service.configured, "backend": service.backend, "model": service.model,
            "device": service.device, "compute_type": service.compute_type,
            "language": service.language,
            "base_url": service.base_url if service.backend == "api" else None}

"""Offline checks for Whisper normalization and timestamp citations."""

from pathlib import Path
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).absolute().parents[1]))

from app.whisper_service import (
    WhisperError,
    WhisperService,
    normalize_transcription,
    transcript_content,
)


class FakeTranscriptions:
    def create(self, **kwargs):
        assert kwargs["response_format"] == "verbose_json"
        assert kwargs["timestamp_granularities"] == ["segment"]
        return {"text": "fallback", "language": "zh", "segments": [
            {"start": 1.25, "end": 3.5, "text": "进程由就绪状态进入运行状态。"},
        ]}


class FakeClient:
    def __init__(self):
        self.audio = type("Audio", (), {"transcriptions": FakeTranscriptions()})()


def main() -> None:
    result = normalize_transcription({"segments": [{"start": 0, "end": 1, "text": "你好"}]})
    assert result.text == "你好"
    assert "[Audio 00:00:00.000 - 00:00:01.000]" in transcript_content(result)

    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "lesson.wav"
        path.write_bytes(b"audio")
        result = WhisperService(client=FakeClient()).transcribe(path)
        assert result.language == "zh"
        assert result.segments[0].start == 1.25

    try:
        normalize_transcription({"text": ""})
    except WhisperError:
        pass
    else:
        raise AssertionError("empty transcription must fail")
    print("WHISPER_SERVICE_OK", {"segments": 1, "timestamps": True})


if __name__ == "__main__":
    main()

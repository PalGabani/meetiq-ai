from types import SimpleNamespace

import pytest

from app.services.media import MediaValidationError, detect_audio_mime, probe_audio


def test_audio_type_comes_from_signature_not_extension():
    assert detect_audio_mime(b"RIFF\x00\x00\x00\x00WAVE") == "audio/wav"
    assert detect_audio_mime(b"ID3\x04\x00") == "audio/mpeg"
    assert detect_audio_mime(b"\x00\x00\x00\x18ftypM4A ") == "audio/mp4"
    with pytest.raises(MediaValidationError) as error:
        detect_audio_mime(b"this is not audio")
    assert error.value.code == "UNSUPPORTED_MEDIA"


def test_probe_rejects_audio_over_configured_duration(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.media.settings.max_audio_minutes", 1)
    monkeypatch.setattr(
        "app.services.media.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0,
            stdout='{"format":{"duration":"61"},"streams":[{"codec_type":"audio"}]}',
        ),
    )
    with pytest.raises(MediaValidationError) as error:
        probe_audio(tmp_path / "recording")
    assert error.value.code == "AUDIO_TOO_LONG"


def test_probe_rejects_file_without_audio_stream(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "app.services.media.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0,
            stdout='{"format":{"duration":"5"},"streams":[{"codec_type":"video"}]}',
        ),
    )
    with pytest.raises(MediaValidationError) as error:
        probe_audio(tmp_path / "recording")
    assert error.value.code == "INVALID_MEDIA"


def test_probe_rejects_video_streams_in_audio_uploads(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "app.services.media.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0,
            stdout='{"format":{"duration":"5"},"streams":[{"codec_type":"audio"},{"codec_type":"video"}]}',
        ),
    )
    with pytest.raises(MediaValidationError) as error:
        probe_audio(tmp_path / "recording")
    assert error.value.code == "INVALID_MEDIA"

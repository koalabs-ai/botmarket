"""Tests for the pure media-classification rules used by scripts/retag_media.py."""
import pytest

from api.scripts.retag_media import classify_media


@pytest.mark.parametrize(
    "name,description,capabilities,expected",
    [
        ("whisper", "Whisper transcription server", "", "audio"),
        ("tts-bridge", "Text to speech via TTS engines", "", "audio"),
        ("podcast-fetch", "Fetch podcast feeds", "", "audio"),
        ("music-tag", "Tag your music library", "", "audio"),
        ("ffmpeg-tools", "ffmpeg video converter", "", "video"),
        ("yt-dlp", "Download from YouTube", "", "video"),
        ("stream-hub", "Live stream orchestration", "", "video"),
        ("sd-gen", "Stable Diffusion image generation", "", "image"),
        ("dalle-proxy", "DALL-E image proxy", "", "image"),
        ("photo-exif", "Photo EXIF metadata reader", "", "image"),
        ("svg-tools", "SVG rendering and conversion", "", "image"),
        # precedence: video beats audio on tie ("video transcription")
        ("vid-transcribe", "Video transcription with whisper", "", "video"),
        # audio keyword count beats image (2 audio keywords vs 1 image)
        ("music-photos", "Music and podcast photo gallery", "", "audio"),
        # no clear match -> None (stays in current category)
        ("generic-crm", "Generic CRM connector", "", None),
        ("", "", None, None),
        ("Weather API", "Get weather forecasts", None, None),
        # 'stream' boundary regex rejects data-pipeline / "streamlined" FPs
        ("confluent-kafka-mcp", "Event streaming with Confluent Kafka", "", None),
        ("onboarding", "Create tenants with streamlined setup", "", None),
    ],
)
def test_classify_media(name, description, capabilities, expected):
    assert classify_media(name, description, capabilities) == expected


def test_case_insensitive():
    assert classify_media("FFMPEG", "VIDEO CONVERTER", "") == "video"

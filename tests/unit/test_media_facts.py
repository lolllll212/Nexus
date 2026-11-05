"""Measured media facts: every value must come from the bytes, never a template."""

from __future__ import annotations

import io
import struct

import pytest
from PIL import Image
from starlette.testclient import TestClient

from nexus.application.tools.media_facts import MediaFactsExtractor
from nexus.infrastructure.api.main import create_app

AUTH_HEADERS = {"Authorization": "Bearer sk-test-1"}


def _png_bytes(size: tuple[int, int] = (40, 20), color: tuple[int, int, int] = (255, 0, 0)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def _box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", 8 + len(payload)) + kind + payload


def _mp4_bytes(duration_ms: int = 5000, width: int = 1280, height: int = 720) -> bytes:
    mvhd = struct.pack(">B3s", 0, b"\x00\x00\x00") + struct.pack(">IIII", 0, 0, 1000, duration_ms)
    tkhd = (
        struct.pack(">B3s", 0, b"\x00\x00\x00")
        + struct.pack(">IIIII", 0, 0, 1, 0, duration_ms)
        + struct.pack(">IIhhHH", 0, 0, 0, 0, 0, 0)
        + b"\x00" * 36
        + struct.pack(">II", width << 16, height << 16)
    )
    moov = _box(b"moov", _box(b"mvhd", mvhd) + _box(b"trak", _box(b"tkhd", tkhd)))
    ftyp = _box(b"ftyp", b"isom" + struct.pack(">I", 0x200) + b"isomiso2")
    return ftyp + moov


def test_image_facts_are_measured_from_pixels():
    facts = MediaFactsExtractor.extract(_png_bytes(), "red.png", "image/png")

    assert facts["ok"] is True
    assert facts["kind"] == "image"
    assert facts["size_bytes"] > 0
    assert len(facts["sha256"]) == 64

    image = facts["image"]
    assert image["width"] == 40
    assert image["height"] == 20
    assert image["format"] == "PNG"
    assert image["aspect_ratio"] == "2:1"
    assert image["palette"][0]["hex"] == "#FF0000"
    assert image["palette"][0]["percentage"] == 100.0
    assert image["average_luminance"] == 54.2
    assert all(cell["average_hex"] == "#FF0000" for cell in image["grid_average_colors"].values())


def test_image_facts_change_with_the_actual_image():
    blue = MediaFactsExtractor.extract(_png_bytes(color=(0, 0, 255)), "blue.png", "image/png")
    red = MediaFactsExtractor.extract(_png_bytes(color=(255, 0, 0)), "red.png", "image/png")

    assert blue["image"]["palette"][0]["hex"] == "#0000FF"
    assert blue["sha256"] != red["sha256"]
    assert blue["image"]["average_luminance"] != red["image"]["average_luminance"]


def test_text_file_is_decoded_not_dumped_as_bytes():
    payload = b"line one\nline two\n"
    facts = MediaFactsExtractor.extract(payload, "notes.txt", "text/plain")

    assert facts["kind"] == "text"
    assert facts["text"]["preview"] == "line one\nline two\n"
    assert facts["text"]["lines"] == 3
    assert "line one" in facts["prompt_context"]


def test_binary_payload_is_never_embedded_in_the_context():
    payload = b"\x00\x01\x02\xff\xfe binary blob \x89PNG\r\n\x1a\n" * 10
    facts = MediaFactsExtractor.extract(payload, "blob.bin", "application/octet-stream")

    assert facts["kind"] == "binary"
    assert "text" not in facts
    assert "\x00" not in facts["prompt_context"]
    assert facts["sha256"] in facts["prompt_context"]


def test_mp4_header_yields_real_duration_and_resolution():
    facts = MediaFactsExtractor.extract(_mp4_bytes(), "clip.mp4", "video/mp4")

    assert facts["kind"] == "video"
    assert facts["video"] == {
        "container": "mp4",
        "duration_seconds": 5.0,
        "width": 1280,
        "height": 720,
        "aspect_ratio": "16:9",
    }
    assert "duration 5.0s" in facts["prompt_context"]


def test_video_without_readable_header_is_reported_as_unavailable():
    facts = MediaFactsExtractor.extract(b"not really a video", "clip.mp4", "video/mp4")

    assert facts["kind"] == "video"
    assert "video" not in facts
    assert any("frames were not decoded" in note for note in facts["notes"])


@pytest.fixture()
def client(monkeypatch):
    """Build the app with the Docker sandbox so it imports on Windows too.

    `conftest.py` defaults to the subprocess sandbox, whose adapter imports the
    POSIX-only `resource` module.  The Docker adapter is lazy and imports fine
    everywhere, and these tests never execute sandboxed code.
    """
    monkeypatch.setenv("NEXUS_SANDBOX_BACKEND", "docker")
    return TestClient(create_app(), headers=AUTH_HEADERS)


def test_facts_route_returns_the_same_measurements(client):
    response = client.post(
        "/api/multimodal/facts",
        files={"file": ("red.png", _png_bytes(), "image/png")},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["kind"] == "image"
    assert data["image"]["width"] == 40
    assert data["image"]["palette"][0]["hex"] == "#FF0000"
    assert "prompt_context" in data


def test_facts_route_rejects_empty_upload(client):
    response = client.post(
        "/api/multimodal/facts",
        files={"file": ("empty.png", b"", "image/png")},
    )

    assert response.status_code == 422

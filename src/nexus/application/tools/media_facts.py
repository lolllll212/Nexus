"""Measured media facts — real values only.

Every field returned by :class:`MediaFactsExtractor` is computed from the
uploaded bytes: dimensions/format/palette from Pillow, duration/resolution from
the MP4/MOV container, text from a UTF-8 decode, and hashes from hashlib.
Nothing is inferred, guessed, or templated.  When a decoder is not available the
field is omitted or reported as unavailable instead of being filled in.

This module exists so chat attachments can be described to a model without ever
dumping binary bytes into the prompt, and without the fabricated scene prose
that :mod:`nexus.application.tools.multimodal_perception` still carries.
"""

from __future__ import annotations

import hashlib
import io
import math
import re
import struct
from typing import Any

try:  # Pillow is an optional runtime dependency.
    from PIL import Image, ImageStat

    HAS_PIL = True
except Exception:  # pragma: no cover - exercised only without Pillow
    Image = None  # type: ignore[assignment]
    ImageStat = None  # type: ignore[assignment]
    HAS_PIL = False


MAX_TEXT_CHARS = 200_000
MAX_CONTEXT_TEXT_CHARS = 6_000
_MP4_CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts", b"dinf", b"udta"}
_VIDEO_EXTENSIONS = (".mp4", ".mov", ".m4v")
_AUDIO_EXTENSIONS = (".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".opus", ".webm")
_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".avif")
_TEXT_MIME_PREFIXES = ("text/",)
_TEXT_MIME_SUFFIXES = ("+json", "+xml", "+yaml")
_TEXT_MIME_EXACT = {
    "application/json",
    "application/xml",
    "application/yaml",
    "application/x-yaml",
    "application/toml",
    "application/javascript",
    "application/x-sh",
    "application/sql",
}
_SNIFF_IMAGE_MAGIC = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
    b"BM",
    b"RIFF",
)


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{r:02X}{g:02X}{b:02X}"


def _color_name(r: int, g: int, b: int) -> str:
    """Coarse, honest colour name used only as a label next to the exact hex."""
    mx, mn = max(r, g, b), min(r, g, b)
    if mx - mn < 18:
        if mx < 60:
            return "near-black grey"
        if mx > 200:
            return "near-white grey"
        return "neutral grey"
    if r >= g and r >= b:
        if g > b + 40:
            return "yellow/orange"
        return "red/magenta"
    if g >= r and g >= b:
        if r > b + 40:
            return "yellow-green"
        return "green"
    if r > g + 20:
        return "magenta/blue"
    return "blue/cyan"


def _guess_kind(filename: str, mime: str, data: bytes) -> str:
    lowered = filename.lower()
    mime = (mime or "").lower()
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    if lowered.endswith(_IMAGE_EXTENSIONS):
        return "image"
    if lowered.endswith(_VIDEO_EXTENSIONS):
        return "video"
    if lowered.endswith(_AUDIO_EXTENSIONS):
        return "audio"
    if mime.startswith(_TEXT_MIME_PREFIXES) or mime in _TEXT_MIME_EXACT:
        return "text"
    if mime.endswith(_TEXT_MIME_SUFFIXES):
        return "text"
    if data.startswith(_SNIFF_IMAGE_MAGIC):
        return "image"
    if data[4:8] == b"ftyp":
        return "video"
    return "binary"


def _is_text_bytes(data: bytes) -> bool:
    if not data:
        return False
    sample = data[:8192]
    if b"\x00" in sample:
        return False
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _image_facts(data: bytes) -> dict[str, Any] | None:
    if not HAS_PIL:
        return None
    try:
        with Image.open(io.BytesIO(data)) as img:
            width, height = img.size
            fmt = (img.format or "").upper() or None
            mode = img.mode
            rgb = img.convert("RGB")
            stat = ImageStat.Stat(rgb)
            mean_r, mean_g, mean_b = (int(x) for x in stat.mean[:3])
            luminance = round(0.2126 * mean_r + 0.7152 * mean_g + 0.0722 * mean_b, 1)
            rms = math.sqrt(sum(float(s) ** 2 for s in stat.stddev[:3]) / 3.0)
            contrast = round(min(rms / 128.0, 1.0), 3)

            small = rgb.resize((64, 64), Image.Resampling.LANCZOS)
            colors = small.getcolors(maxcolors=4096) or []
            colors.sort(key=lambda item: item[0], reverse=True)
            total = 64 * 64
            palette: list[dict[str, Any]] = []
            for count, col in colors[:6]:
                pixel = tuple(col) if isinstance(col, tuple) else ()
                if len(pixel) < 3:
                    continue
                r, g, b = int(pixel[0]), int(pixel[1]), int(pixel[2])
                palette.append(
                    {
                        "hex": _rgb_to_hex(r, g, b),
                        "rgb": [r, g, b],
                        "percentage": round((count / total) * 100, 1),
                        "name": _color_name(r, g, b),
                    }
                )

            grid: dict[str, dict[str, Any]] = {}
            cell_w, cell_h = max(1, width // 3), max(1, height // 3)
            cells = (
                ("top_left", 0, 0),
                ("top_center", 1, 0),
                ("top_right", 2, 0),
                ("mid_left", 0, 1),
                ("center", 1, 1),
                ("mid_right", 2, 1),
                ("bottom_left", 0, 2),
                ("bottom_center", 1, 2),
                ("bottom_right", 2, 2),
            )
            for name, cx, cy in cells:
                box = (cx * cell_w, cy * cell_h, (cx + 1) * cell_w, (cy + 1) * cell_h)
                cell = rgb.crop(box).resize((1, 1), Image.Resampling.BOX)
                cell_pixel = cell.getpixel((0, 0))
                if isinstance(cell_pixel, tuple):
                    r, g, b = (int(v) for v in cell_pixel[:3])
                else:
                    r = g = b = int(cell_pixel or 0)
                grid[name] = {
                    "average_hex": _rgb_to_hex(r, g, b),
                    "average_luminance": round(0.2126 * r + 0.7152 * g + 0.0722 * b, 1),
                }

            return {
                "width": width,
                "height": height,
                "format": fmt,
                "mode": mode,
                "aspect_ratio": _aspect_ratio(width, height),
                "average_luminance": luminance,
                "contrast": contrast,
                "palette": palette,
                "grid_average_colors": grid,
            }
    except Exception:
        return None


def _aspect_ratio(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return "unknown"
    divisor = math.gcd(width, height)
    return f"{width // divisor}:{height // divisor}"


def _iter_mp4_boxes(data: bytes, start: int, end: int):
    offset = start
    while offset + 8 <= end:
        size, kind = struct.unpack(">I4s", data[offset : offset + 8])
        header = 8
        if size == 1:
            if offset + 16 > end:
                return
            size = struct.unpack(">Q", data[offset + 8 : offset + 16])[0]
            header = 16
        elif size == 0:
            size = end - offset
        if size < header or offset + size > end:
            return
        yield kind, offset + header, offset + size
        offset += size


def _mp4_metadata(data: bytes) -> dict[str, Any] | None:
    """Read duration/resolution straight out of the MP4/MOV box tree."""
    if len(data) < 16 or data[4:8] != b"ftyp":
        return None

    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None

    def walk(start: int, end: int) -> None:
        nonlocal duration_seconds, width, height
        for kind, body_start, body_end in _iter_mp4_boxes(data, start, end):
            if kind in _MP4_CONTAINERS:
                walk(body_start, body_end)
                continue
            payload = data[body_start:body_end]
            if kind == b"mvhd" and len(payload) >= 20 and duration_seconds is None:
                version = payload[0]
                if version == 1 and len(payload) >= 32:
                    timescale, duration = struct.unpack(">IQ", payload[20:32])
                else:
                    timescale, duration = struct.unpack(">II", payload[12:20])
                if timescale:
                    duration_seconds = round(duration / timescale, 3)
            elif kind == b"tkhd" and width is None:
                version = payload[0]
                # width/height sit after the track header's fixed fields and
                # 36-byte matrix, stored as 16.16 fixed point.
                # v0: 4 (version/flags) + 16 (times/track) + 4 (duration)
                #     + 8 + 2 + 2 + 2 + 2 + 36 = 76
                # v1: the same with 8-byte times/duration = 88
                offset = 88 if version == 1 else 76
                if len(payload) >= offset + 8:
                    fixed_w, fixed_h = struct.unpack(">II", payload[offset : offset + 8])
                    candidate_w, candidate_h = fixed_w >> 16, fixed_h >> 16
                    if candidate_w > 0 and candidate_h > 0:
                        width, height = candidate_w, candidate_h

    walk(0, len(data))
    if duration_seconds is None and width is None:
        return None
    facts: dict[str, Any] = {"container": "mp4"}
    if duration_seconds is not None:
        facts["duration_seconds"] = duration_seconds
    if width and height:
        facts["width"] = width
        facts["height"] = height
        facts["aspect_ratio"] = _aspect_ratio(width, height)
    return facts


def _text_preview(data: bytes) -> dict[str, Any]:
    decoded = data[:MAX_TEXT_CHARS].decode("utf-8", errors="replace")
    # Drop control characters except tab/newline so the preview stays prompt-safe.
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", decoded)
    truncated = len(decoded) >= MAX_TEXT_CHARS
    preview = cleaned[:MAX_CONTEXT_TEXT_CHARS]
    return {
        "characters": len(cleaned),
        "lines": cleaned.count("\n") + 1 if cleaned else 0,
        "preview": preview,
        "truncated": truncated or len(cleaned) > len(preview),
    }


def _human_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


def _format_context(facts: dict[str, Any]) -> str:
    lines: list[str] = []
    header = f"{facts['filename']} — {facts['mime']}, {_human_size(facts['size_bytes'])}"
    if facts["kind"] == "image" and facts.get("image"):
        image = facts["image"]
        header += f", {image['width']}x{image['height']} {image.get('format') or ''}".rstrip()
    lines.append(header)
    lines.append(f"  sha256: {facts['sha256']}")

    image = facts.get("image")
    if image:
        palette = image.get("palette") or []
        if palette:
            lines.append(
                "  palette: " + ", ".join(f"{entry['hex']} {entry['percentage']}%" for entry in palette)
            )
        lines.append(
            f"  mean luminance {image['average_luminance']}/255, "
            f"RMS contrast {image['contrast']}, aspect {image['aspect_ratio']}"
        )
        grid = image.get("grid_average_colors") or {}
        if grid:
            lines.append(
                "  3x3 mean colours: "
                + " | ".join(f"{name} {cell['average_hex']}" for name, cell in grid.items())
            )

    video = facts.get("video")
    if video:
        parts = [f"container {video['container']}"]
        if "duration_seconds" in video:
            parts.append(f"duration {video['duration_seconds']}s")
        if "width" in video and "height" in video:
            parts.append(f"{video['width']}x{video['height']}")
        lines.append("  " + ", ".join(parts))

    text = facts.get("text")
    if text:
        lines.append(f"  {text['characters']} characters, {text['lines']} lines")
        lines.append("  content:")
        lines.append("  ```")
        for line in text["preview"].splitlines() or [""]:
            lines.append(f"  {line}")
        lines.append("  ```")

    for note in facts.get("notes", []):
        lines.append(f"  {note}")
    return "\n".join(lines)


class MediaFactsExtractor:
    """Compute real, reproducible facts about an uploaded file."""

    @classmethod
    def extract(cls, data: bytes, filename: str, mime: str = "") -> dict[str, Any]:
        kind = _guess_kind(filename, mime, data)
        notes: list[str] = []

        image_facts = _image_facts(data) if kind == "image" else None
        if kind == "image" and image_facts is None:
            notes.append("image could not be decoded by Pillow; no pixel facts are available")
        video_facts = _mp4_metadata(data) if kind == "video" else None
        if kind == "video" and video_facts is None:
            notes.append(
                "video container could not be parsed (only MP4/MOV headers are readable here); "
                "frames were not decoded"
            )

        text_facts = None
        if kind in ("text", "binary") and _is_text_bytes(data):
            if kind == "binary":
                kind = "text"
            text_facts = _text_preview(data)
        elif kind == "text":
            notes.append("file is labelled text but is not valid UTF-8; no text was extracted")

        facts: dict[str, Any] = {
            "ok": True,
            "kind": kind,
            "filename": filename or "upload",
            "mime": mime or "application/octet-stream",
            "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "notes": notes,
        }
        if image_facts:
            facts["image"] = image_facts
        if video_facts:
            facts["video"] = video_facts
        if text_facts:
            facts["text"] = text_facts
        facts["prompt_context"] = _format_context(facts)
        return facts

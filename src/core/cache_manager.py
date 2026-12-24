"""FastF1 local disk cache management."""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

import fastf1

logger = logging.getLogger(__name__)

_ACTIVE_CACHE_DIR: Path | None = None


def _resolve_default_cache_dir() -> Path:
    """Choose a local non-OneDrive directory for FastF1's binary cache."""
    candidates: list[Path] = []
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "F1TelemetryStudio" / "cache")

    scratch_fallback = (
        Path.home() / ".gemini" / "antigravity" / "scratch" / "f1-telemetry-env" / "cache"
    )
    candidates.append(scratch_fallback)
    candidates.append(Path.cwd() / "cache_f1")

    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return candidate
        except OSError:
            continue

    fallback = Path.cwd() / "cache_f1"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def init_cache(custom_dir: Path | str | None = None) -> Path:
    """Initialize and enable the FastF1 disk cache."""
    global _ACTIVE_CACHE_DIR

    cache_dir = Path(custom_dir) if custom_dir else _resolve_default_cache_dir()
    cache_dir.mkdir(parents=True, exist_ok=True)
    if hasattr(fastf1.Cache, "configure"):
        fastf1.Cache.configure(cache_dir=str(cache_dir))
    else:
        fastf1.Cache.enable_cache(str(cache_dir))
    _ACTIVE_CACHE_DIR = cache_dir
    logger.info("FastF1 cache enabled at: %s", cache_dir)
    return cache_dir


def get_active_cache_dir() -> Path:
    """Return the active cache path, initializing it if needed."""
    if _ACTIVE_CACHE_DIR is None:
        return init_cache()
    return _ACTIVE_CACHE_DIR


def get_cache_size_mb(cache_dir: Path | None = None) -> float:
    """Calculate total size in megabytes of the FastF1 cache folder."""
    target = cache_dir or _ACTIVE_CACHE_DIR
    if target is None or not target.exists():
        return 0.0

    total_bytes = sum(
        f.stat().st_size for f in target.rglob("*") if f.is_file()
    )
    return round(total_bytes / (1024 * 1024), 1)


def clear_cache(cache_dir: Path | None = None) -> None:
    """Safely clear cached FastF1 session files."""
    target = cache_dir or get_active_cache_dir()
    if not target.exists():
        return

    try:
        fastf1.Cache.clear_cache(str(target))
    except Exception:
        for child in target.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)

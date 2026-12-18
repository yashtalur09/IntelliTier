"""
Local System Live Tracker & OS-Level File Tier Predictor

Provides:
1. Real-time local directory scanning via os.scandir / os.stat (no CSV upload required).
2. Live background delta tracking that detects file creations, deletions, size changes,
   and mtime/atime updates in real time while tracking is active.
3. Automatic OS-feature extraction and deterministic tier classification (HOT / COOL / ARCHIVE)
   for both scanned system files and individually inspected local/uploaded files.
"""

import ctypes
from ctypes import wintypes
import math
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

# Directories skipped by default during live local scans to avoid massive dependency trees
DEFAULT_IGNORE_DIRS = {
    "node_modules",
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    ".pytest_cache",
    ".mypy_cache",
    "dist",
    "build",
    "$RECYCLE.BIN",
    "System Volume Information",
    "AppData",
}

EXTENSION_CATEGORIES = {
    # Documents & Office
    ".pdf": "Documents",
    ".doc": "Documents",
    ".docx": "Documents",
    ".txt": "Documents",
    ".md": "Documents",
    ".rtf": "Documents",
    ".csv": "Data & Spreadsheets",
    ".xlsx": "Data & Spreadsheets",
    ".xls": "Data & Spreadsheets",
    ".parquet": "Data & Spreadsheets",
    ".json": "Data & Spreadsheets",
    ".xml": "Data & Spreadsheets",
    ".ppt": "Documents",
    ".pptx": "Documents",
    # Code & Projects
    ".py": "Code & Dev",
    ".js": "Code & Dev",
    ".jsx": "Code & Dev",
    ".ts": "Code & Dev",
    ".tsx": "Code & Dev",
    ".html": "Code & Dev",
    ".css": "Code & Dev",
    ".java": "Code & Dev",
    ".cpp": "Code & Dev",
    ".c": "Code & Dev",
    ".go": "Code & Dev",
    ".rs": "Code & Dev",
    ".sql": "Code & Dev",
    ".ipynb": "Code & Dev",
    # Media
    ".png": "Media",
    ".jpg": "Media",
    ".jpeg": "Media",
    ".gif": "Media",
    ".webp": "Media",
    ".svg": "Media",
    ".mp4": "Media",
    ".mov": "Media",
    ".mkv": "Media",
    ".mp3": "Media",
    ".wav": "Media",
    # Archives & Binaries
    ".zip": "Archives & Installers",
    ".rar": "Archives & Installers",
    ".7z": "Archives & Installers",
    ".tar": "Archives & Installers",
    ".gz": "Archives & Installers",
    ".exe": "Archives & Installers",
    ".msi": "Archives & Installers",
    ".iso": "Archives & Installers",
    # ML & Models
    ".joblib": "ML & Artifacts",
    ".pkl": "ML & Artifacts",
    ".pt": "ML & Artifacts",
    ".onnx": "ML & Artifacts",
    ".h5": "ML & Artifacts",
}


def categorize_extension(ext: str) -> str:
    ext_lower = (ext or "").lower()
    if not ext_lower:
        return "Other"
    if not ext_lower.startswith("."):
        ext_lower = f".{ext_lower}"
    return EXTENSION_CATEGORIES.get(ext_lower, "Other")


def get_preset_paths() -> List[Dict[str, str]]:
    """Return common user folders on this machine that actually exist."""
    home = Path.home()
    candidates = [
        ("Demo Folder (demo_files)", Path(__file__).parent.parent / "demo_files"),
        ("Desktop", home / "Desktop"),
        ("Documents", home / "Documents"),
        ("Downloads", home / "Downloads"),
        ("Project Workspace", Path(__file__).parent.parent),
        ("User Home", home),
    ]
    presets = []
    for label, p in candidates:
        try:
            if p.exists() and p.is_dir():
                presets.append({"label": label, "path": str(p.resolve())})
        except (PermissionError, OSError):
            continue
    return presets


def score_local_file(
    size_bytes: int,
    days_since_last_access: float,
    days_since_last_modified: float,
    file_age_days: float,
    activity_span_days: float,
    extension: str = "",
    observed_events: int = 1,
) -> Dict[str, Any]:
    """
    Deterministic OS-Feature Storage Tier Classifier for Local Files.

    Evaluates 4 real OS-extracted behavioral signals (0..100 score):
      1. Recency Score (50% weight): based on min(days_since_last_access, days_since_last_modified)
      2. Modification / Burst Activity (25% weight): recent edits + live observed filesystem events
      3. File Category & Workload Hint (15% weight): active code/docs/data vs archives/installers
      4. Size Efficiency & Lifecycle Span (10% weight): active small/medium files vs large cold blobs

    Thresholds:
      - score >= 62.0 -> HOT
      - 35.0 <= score < 62.0 -> COOL
      - score < 35.0 -> ARCHIVE
    """
    effective_idle_days = max(0.0, min(days_since_last_access, days_since_last_modified))

    # 1. Recency component (0..100) using smooth exponential decay
    # <= 1 day: ~95-100, 7 days: ~70, 30 days: ~40, 90 days: ~15, 180+ days: <5
    recency_score = 100.0 * math.exp(-effective_idle_days / 28.0)

    # 2. Modification & Live Observed Activity (0..100)
    mod_recency = 100.0 * math.exp(-max(0.0, days_since_last_modified) / 35.0)
    event_boost = min(25.0, max(0, observed_events - 1) * 8.0)
    activity_score = min(100.0, 0.8 * mod_recency + event_boost)

    # 3. Workload / Category Hint (0..100)
    category = categorize_extension(extension)
    category_weights = {
        "Code & Dev": 82.0,
        "Data & Spreadsheets": 75.0,
        "Documents": 68.0,
        "ML & Artifacts": 60.0,
        "Media": 48.0,
        "Other": 50.0,
        "Archives & Installers": 25.0,
    }
    category_score = category_weights.get(category, 50.0)

    # 4. Size & Lifecycle Span (0..100)
    # Very large cold files (>500 MB) are penalized toward archival unless recently active
    size_mb = size_bytes / (1024.0 * 1024.0)
    if size_mb <= 5:
        size_score = 75.0
    elif size_mb <= 100:
        size_score = 60.0
    elif size_mb <= 500:
        size_score = 40.0
    else:
        size_score = 20.0

    composite_score = round(
        0.50 * recency_score
        + 0.25 * activity_score
        + 0.15 * category_score
        + 0.10 * size_score,
        2,
    )

    if composite_score >= 62.0:
        tier = "HOT"
    elif composite_score >= 35.0:
        tier = "COOL"
    else:
        tier = "ARCHIVE"

    # Compute smooth class probabilities around thresholds (35 and 62)
    dist_hot = math.exp(-((composite_score - 80.0) ** 2) / (2 * 20.0 ** 2))
    dist_cool = math.exp(-((composite_score - 48.5) ** 2) / (2 * 16.0 ** 2))
    dist_arch = math.exp(-((composite_score - 17.5) ** 2) / (2 * 18.0 ** 2))

    # Boost predicted class slightly so argmax strictly matches tier
    if tier == "HOT":
        dist_hot = max(dist_hot, max(dist_cool, dist_arch) * 1.35)
    elif tier == "COOL":
        dist_cool = max(dist_cool, max(dist_hot, dist_arch) * 1.35)
    else:
        dist_arch = max(dist_arch, max(dist_hot, dist_cool) * 1.35)

    total_w = dist_hot + dist_cool + dist_arch
    probs = {
        "ARCHIVE": round(dist_arch / total_w, 4),
        "COOL": round(dist_cool / total_w, 4),
        "HOT": round(dist_hot / total_w, 4),
    }
    confidence = probs[tier]

    reasons = []
    if effective_idle_days <= 3:
        reasons.append(f"Recently active ({effective_idle_days:.1f} days idle)")
    elif effective_idle_days <= 30:
        reasons.append(f"Moderate recency ({effective_idle_days:.1f} days idle)")
    else:
        reasons.append(f"Long idle gap ({effective_idle_days:.1f} days since last access/modification)")

    if observed_events > 1:
        reasons.append(f"Detected {observed_events} live filesystem changes during tracking")
    if category == "Archives & Installers":
        reasons.append("Archive/installer file type typically suits colder storage")
    elif category in ("Code & Dev", "Data & Spreadsheets", "Documents"):
        reasons.append(f"{category} file type typically belongs to active workflows")
    if size_mb > 500:
        reasons.append(f"Large file size ({size_mb:.1f} MB) increases HOT storage cost")

    return {
        "predicted_tier": tier,
        "confidence": confidence,
        "class_probabilities": probs,
        "os_activity_score": composite_score,
        "category": category,
        "effective_idle_days": round(effective_idle_days, 4),
        "component_scores": {
            "recency_score": round(recency_score, 2),
            "activity_score": round(activity_score, 2),
            "category_score": round(category_score, 2),
            "size_score": round(size_score, 2),
        },
        "reason": "; ".join(reasons),
    }


def extract_os_file_features(file_path: str, observed_events: int = 1) -> Dict[str, Any]:
    """Read real OS metadata from disk via os.stat() and classify the file."""
    p = Path(file_path).expanduser().resolve()
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"Local file not found: {file_path}")

    st = p.stat()
    now = time.time()
    atime = st.st_atime
    mtime = st.st_mtime
    ctime = st.st_ctime

    sec_since_access = max(0.0, now - atime)
    days_since_access = sec_since_access / 86400.0
    sec_since_mod = max(0.0, now - mtime)
    days_since_mod = sec_since_mod / 86400.0
    file_age_days = max(0.0, (now - ctime) / 86400.0)
    span_seconds = max(0.0, mtime - ctime)
    span_days = span_seconds / 86400.0

    scoring = score_local_file(
        size_bytes=st.st_size,
        days_since_last_access=days_since_access,
        days_since_last_modified=days_since_mod,
        file_age_days=file_age_days,
        activity_span_days=span_days,
        extension=p.suffix,
        observed_events=observed_events,
    )

    return {
        "filename": p.name,
        "full_path": str(p),
        "extension": p.suffix.lower() or "none",
        "category": scoring["category"],
        "size_bytes": int(st.st_size),
        "days_since_last_access": round(days_since_access, 4),
        "seconds_since_last_access": round(sec_since_access, 2),
        "days_since_last_modified": round(days_since_mod, 4),
        "file_age_days": round(file_age_days, 4),
        "activity_span_seconds": round(span_seconds, 2),
        "activity_span_days": round(span_days, 4),
        "last_modified_iso": datetime.fromtimestamp(mtime, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S"),
        "last_accessed_iso": datetime.fromtimestamp(atime, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S"),
        "observed_events": observed_events,
        "extraction_source": "os_stat_live",
        **scoring,
    }


def scan_directory_to_dataframe(
    root_path: str,
    max_files: int = 2500,
    ignore_heavy_dirs: bool = True,
    previous_snapshot: Optional[Dict[str, Tuple[float, float, int, int]]] = None,
) -> Tuple[pd.DataFrame, Dict[str, Tuple[float, float, int, int]], Dict[str, int]]:
    """
    Walk root_path using os.scandir and produce:
      1. DataFrame compatible with FastAPI dashboard, file explorer, and optimization endpoints.
      2. Snapshot dict {full_path: (mtime, atime, size, observed_events)} for live delta tracking.
      3. Change stats {'added': int, 'modified': int, 'total_scanned': int}.
    """
    root = Path(root_path).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Directory does not exist: {root_path}")

    now = time.time()
    prev = previous_snapshot or {}
    new_snapshot: Dict[str, Tuple[float, float, int, int]] = {}
    rows: List[Dict[str, Any]] = []
    added_count = 0
    modified_count = 0

    stack = [str(root)]
    while stack and len(rows) < max_files:
        current_dir = stack.pop()
        try:
            with os.scandir(current_dir) as it:
                for entry in it:
                    if len(rows) >= max_files:
                        break
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if ignore_heavy_dirs and entry.name in DEFAULT_IGNORE_DIRS:
                                continue
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            st = entry.stat(follow_symlinks=False)
                            full_path = entry.path
                            rel_path = os.path.relpath(full_path, str(root)).replace("\\", "/")
                            ext = Path(entry.name).suffix.lower()

                            prev_entry = prev.get(full_path)
                            if prev_entry is None:
                                observed_events = 1
                                if prev:
                                    added_count += 1
                            else:
                                prev_mtime, prev_atime, prev_size, prev_events = prev_entry
                                changed = (
                                    abs(st.st_mtime - prev_mtime) > 0.5
                                    or abs(st.st_atime - prev_atime) > 1.0
                                    or st.st_size != prev_size
                                )
                                if changed:
                                    observed_events = prev_events + 1
                                    modified_count += 1
                                else:
                                    observed_events = prev_events

                            new_snapshot[full_path] = (st.st_mtime, st.st_atime, st.st_size, observed_events)

                            sec_since_access = max(0.0, now - st.st_atime)
                            days_since_access = sec_since_access / 86400.0
                            days_since_mod = max(0.0, (now - st.st_mtime) / 86400.0)
                            file_age_days = max(0.0, (now - st.st_ctime) / 86400.0)
                            span_seconds = max(0.0, st.st_mtime - st.st_ctime)
                            span_days = span_seconds / 86400.0

                            scoring = score_local_file(
                                size_bytes=st.st_size,
                                days_since_last_access=days_since_access,
                                days_since_last_modified=days_since_mod,
                                file_age_days=file_age_days,
                                activity_span_days=span_days,
                                extension=ext,
                                observed_events=observed_events,
                            )

                            recent_5m = 1 if min(sec_since_access, max(0.0, now - st.st_mtime)) <= 300 else 0
                            io_zone = "WARM" if scoring["predicted_tier"] in ("HOT", "COOL") else "COLD"

                            rows.append({
                                "filename": rel_path,
                                "full_path": full_path,
                                "application": scoring["category"],
                                "extension": ext or "none",
                                "storage_tier": scoring["predicted_tier"],
                                "activity_score": round(scoring["os_activity_score"] / 100.0, 4),
                                "total_accesses": observed_events,
                                "read_count": observed_events,
                                "write_count": 1 if days_since_mod <= 1.0 else 0,
                                "read_ratio": 1.0 if days_since_mod > 1.0 else 0.5,
                                "unique_access_days": 1,
                                "accesses_last_7_days": observed_events if scoring["effective_idle_days"] <= 7 else 0,
                                "accesses_last_30_days": observed_events if scoring["effective_idle_days"] <= 30 else 0,
                                "accesses_last_5_min": recent_5m,
                                "access_frequency": round(observed_events / max(1.0, file_age_days * 1440.0), 6),
                                "average_access_interval": round(span_seconds / max(1, observed_events), 2),
                                "median_access_interval": round(span_seconds / max(1, observed_events), 2),
                                "days_since_last_access": round(days_since_access, 4),
                                "seconds_since_last_access": round(sec_since_access, 2),
                                "days_since_last_modified": round(days_since_mod, 4),
                                "first_access_timestamp": round(st.st_ctime, 2),
                                "last_access_timestamp": round(max(st.st_atime, st.st_mtime), 2),
                                "file_age_days": round(file_age_days, 4),
                                "activity_span_days": round(span_days, 4),
                                "activity_span_seconds": round(span_seconds, 2),
                                "average_request_io_size": float(st.st_size),
                                "median_request_io_size": float(st.st_size),
                                "total_request_io_bytes": int(st.st_size),
                                "average_response_io_size": float(st.st_size),
                                "total_response_io_bytes": int(st.st_size),
                                "average_disk_io_size": float(st.st_size),
                                "total_disk_io_bytes": int(st.st_size),
                                "cache_hit_count": 0,
                                "cache_miss_count": 0,
                                "cache_hit_ratio": 0.0,
                                "flash_cache_ratio": 0.0,
                                "dominant_io_zone": io_zone,
                                "dominant_service_class": "LOCAL_FILESYSTEM",
                                "dominant_redundancy_type": "LOCAL_DISK",
                                "estimated_file_size_bytes_proxy": int(st.st_size),
                                "prediction_reason": scoring["reason"],
                            })
                    except (PermissionError, OSError):
                        continue
        except (PermissionError, OSError):
            continue

    df = pd.DataFrame(rows) if rows else pd.DataFrame(columns=[
        "filename", "full_path", "application", "extension", "storage_tier",
        "activity_score", "total_accesses", "accesses_last_5_min",
        "days_since_last_access", "seconds_since_last_access", "cache_hit_ratio",
        "average_request_io_size", "read_ratio", "estimated_file_size_bytes_proxy",
        "total_request_io_bytes", "total_disk_io_bytes", "dominant_io_zone",
        "dominant_service_class",
    ])
    stats = {
        "added": added_count,
        "modified": modified_count,
        "total_scanned": len(df),
    }
    return df, new_snapshot, stats


class LiveTrackerManager:
    """Manages background live filesystem polling when pointed at a local folder."""

    def __init__(self, poll_interval_seconds: int = 8):
        self.poll_interval = poll_interval_seconds
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self.active_source: str = "thesios"  # 'thesios' or 'local'
        self.local_root: Optional[str] = None
        self.max_files: int = 2500
        self.ignore_heavy_dirs: bool = True
        self.df_local: Optional[pd.DataFrame] = None
        self.snapshot: Dict[str, Tuple[float, float, int, int]] = {}
        self.last_scan_at: Optional[str] = None
        self.last_stats: Dict[str, int] = {"added": 0, "modified": 0, "total_scanned": 0}
        self.total_live_events: int = 0
        self.tracking_engine: str = "windows_api_ReadDirectoryChangesW" if sys.platform == "win32" else "polling_os_stat"

    def start_local_tracking(
        self,
        root_path: str,
        max_files: int = 2500,
        ignore_heavy_dirs: bool = True,
    ) -> Dict[str, Any]:
        # Stop any previous watcher so the new folder gets a fresh OS handle
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

        # Perform immediate initial scan synchronously so caller gets fresh data right away
        df, snap, stats = scan_directory_to_dataframe(
            root_path=root_path,
            max_files=max_files,
            ignore_heavy_dirs=ignore_heavy_dirs,
            previous_snapshot=None,
        )
        resolved = str(Path(root_path).expanduser().resolve())
        with self._lock:
            self.active_source = "local"
            self.local_root = resolved
            self.max_files = max_files
            self.ignore_heavy_dirs = ignore_heavy_dirs
            self.df_local = df
            self.snapshot = snap
            self.last_stats = stats
            self.total_live_events = 0
            self.last_scan_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        self._ensure_worker_running()
        return self.get_status()

    def refresh_once(self) -> Dict[str, Any]:
        with self._lock:
            if self.active_source != "local" or not self.local_root:
                return self.get_status()
            root_path = self.local_root
            max_files = self.max_files
            ignore_heavy = self.ignore_heavy_dirs
            prev_snap = self.snapshot

        df, snap, stats = scan_directory_to_dataframe(
            root_path=root_path,
            max_files=max_files,
            ignore_heavy_dirs=ignore_heavy,
            previous_snapshot=prev_snap,
        )
        with self._lock:
            self.df_local = df
            self.snapshot = snap
            self.last_stats = stats
            self.total_live_events += stats.get("added", 0) + stats.get("modified", 0)
            self.last_scan_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return self.get_status()

    def stop_local_tracking(self) -> Dict[str, Any]:
        self._stop_event.set()
        with self._lock:
            self.active_source = "thesios"
        return self.get_status()

    def get_active_dataframe(self, thesios_df: Optional[pd.DataFrame]) -> Optional[pd.DataFrame]:
        with self._lock:
            if self.active_source == "local" and self.df_local is not None:
                return self.df_local
        return thesios_df

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "active_source": self.active_source,
                "local_root": self.local_root,
                "last_scan_at": self.last_scan_at,
                "poll_interval_seconds": self.poll_interval,
                "tracking_engine": self.tracking_engine,
                "total_local_files": len(self.df_local) if self.df_local is not None else 0,
                "last_stats": dict(self.last_stats),
                "total_live_events": self.total_live_events,
                "presets": get_preset_paths(),
            }

    def _run_windows_watcher(self, root_path: str) -> bool:
        """
        Use Windows native ReadDirectoryChangesW (overlapped I/O) via kernel32.dll
        for instant OS-level filesystem notifications without external dependencies.
        Returns True if it ran cleanly until stop_event, False if handle creation failed.
        """
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        FILE_LIST_DIRECTORY = 0x0001
        FILE_SHARE_READ = 0x00000001
        FILE_SHARE_WRITE = 0x00000002
        FILE_SHARE_DELETE = 0x00000004
        OPEN_EXISTING = 3
        FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
        FILE_FLAG_OVERLAPPED = 0x40000000
        INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
        WAIT_OBJECT_0 = 0x00000000

        NOTIFY_FLAGS = (
            0x00000001  # FILE_NOTIFY_CHANGE_FILE_NAME
            | 0x00000002  # FILE_NOTIFY_CHANGE_DIR_NAME
            | 0x00000008  # FILE_NOTIFY_CHANGE_SIZE
            | 0x00000010  # FILE_NOTIFY_CHANGE_LAST_WRITE
            | 0x00000020  # FILE_NOTIFY_CHANGE_LAST_ACCESS
        )

        class OVERLAPPED(ctypes.Structure):
            _fields_ = [
                ("Internal", ctypes.POINTER(ctypes.c_ulong)),
                ("InternalHigh", ctypes.POINTER(ctypes.c_ulong)),
                ("Offset", wintypes.DWORD),
                ("OffsetHigh", wintypes.DWORD),
                ("hEvent", wintypes.HANDLE),
            ]

        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.CreateEventW.restype = wintypes.HANDLE

        handle = kernel32.CreateFileW(
            root_path,
            FILE_LIST_DIRECTORY,
            FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
            None,
            OPEN_EXISTING,
            FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OVERLAPPED,
            None,
        )
        if not handle or handle == INVALID_HANDLE_VALUE:
            return False

        event = kernel32.CreateEventW(None, True, False, None)
        if not event:
            kernel32.CloseHandle(handle)
            return False

        buf = ctypes.create_string_buffer(8192)
        bytes_returned = wintypes.DWORD()

        try:
            while not self._stop_event.is_set():
                kernel32.ResetEvent(event)
                ov = OVERLAPPED()
                ov.hEvent = event

                ok = kernel32.ReadDirectoryChangesW(
                    handle,
                    buf,
                    len(buf),
                    True,  # watch subtree
                    NOTIFY_FLAGS,
                    ctypes.byref(bytes_returned),
                    ctypes.byref(ov),
                    None,
                )
                if not ok:
                    break

                # Wait in 500ms slices so shutdown is responsive
                while not self._stop_event.is_set():
                    res = kernel32.WaitForSingleObject(event, 500)
                    if res == WAIT_OBJECT_0:
                        if kernel32.GetOverlappedResult(handle, ctypes.byref(ov), ctypes.byref(bytes_returned), False):
                            # Small debounce for multi-write saves, then refresh snapshot
                            self._stop_event.wait(0.25)
                            if not self._stop_event.is_set():
                                self.refresh_once()
                        break
        finally:
            kernel32.CancelIo(handle)
            kernel32.CloseHandle(event)
            kernel32.CloseHandle(handle)
        return True

    def _ensure_worker_running(self):
        self._stop_event.clear()
        if self._thread is not None and self._thread.is_alive():
            return

        def _loop():
            with self._lock:
                root_path = self.local_root
            if sys.platform == "win32" and root_path:
                self.tracking_engine = "windows_api_ReadDirectoryChangesW"
                ran_win = self._run_windows_watcher(root_path)
                if ran_win or self._stop_event.is_set():
                    return

            # Fallback polling loop
            self.tracking_engine = "polling_os_stat"
            while not self._stop_event.is_set():
                self._stop_event.wait(self.poll_interval)
                if self._stop_event.is_set():
                    break
                try:
                    with self._lock:
                        is_local = self.active_source == "local" and self.local_root is not None
                    if is_local:
                        self.refresh_once()
                except Exception as e:
                    print(f"[LiveTracker] Poll error: {e}")

        self._thread = threading.Thread(target=_loop, daemon=True, name="LiveLocalTracker")
        self._thread.start()

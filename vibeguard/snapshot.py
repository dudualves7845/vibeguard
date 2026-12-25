"""Snapshot engine: Captures baseline architecture signatures to detect AI drift."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import asdict, dataclass
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath, PurePosixPath
import tempfile
from threading import RLock
import time
from typing import Dict, List, Optional, Set, Tuple

from .analyzer import CodeAnalyzer, FileAnalysis
from .config import GuardConfig


_ANALYZER_CACHE_VERSION = 1
_ANALYSIS_CACHE_MAX_ENTRIES = 10000


@dataclass
class ProjectSnapshot:
    """Represents a frozen baseline of code structure and symbols."""
    timestamp: float
    total_files: int
    files: Dict[str, Dict]  # rel_path -> serialized FileAnalysis

    discovered: int = 0
    ignored: int = 0

    def to_dict(self) -> Dict:
        return {
            "schema_version": 2,
            "timestamp": self.timestamp,
            "total_files": self.total_files,
            "files": self.files,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "ProjectSnapshot":
        if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
            raise ValueError("Invalid baseline: 'files' must be an object")
        version = data.get("schema_version", 1)
        if type(version) is not int or version not in (1, 2):
            raise ValueError("Unsupported baseline version")
        if data.get("total_files", len(data["files"])) != len(data["files"]):
            raise ValueError("Inconsistent baseline file count")
        files = {}
        seen = set()
        for path, info in data["files"].items():
            path = _baseline_path(path, version, seen)
            if not isinstance(info, dict) or not isinstance(info.get("symbols", []), list):
                raise ValueError("Invalid baseline file metadata")
            files[path] = dict(info, path=path)
            for symbol in info.get("symbols", []):
                if not isinstance(symbol, dict) or not isinstance(symbol.get("name"), str) or not symbol.get("kind"):
                    raise ValueError("Invalid baseline symbol metadata")
        return cls(
            timestamp=data.get("timestamp", 0.0),
            total_files=len(files),
            files=files,
        )


def _baseline_path(path, version, seen):
    if not isinstance(path, str):
        raise ValueError("Invalid baseline path")
    if version == 1 and "\\" in path:
        path = PureWindowsPath(path).as_posix()
    key = os.path.normcase(path)
    if (not path or path == "." or PureWindowsPath(path).drive or
            (os.name == "nt" and "\\" in path) or path.startswith("/") or
            ".." in PurePosixPath(path).parts or PurePosixPath(path).as_posix() != path or key in seen):
        raise ValueError(f"Invalid or colliding baseline path: {path}")
    seen.add(key)
    return path


def load_reference(data, root):
    snapshot = ProjectSnapshot.from_dict(data)
    if data.get("schema_version", 1) == 1 and os.name != "nt":
        for path in data["files"]:
            if "\\" in path and (root / path).exists():
                raise ValueError("Ambiguous legacy path, review literal backslash before migration")
    return snapshot


class AnalysisError(ValueError):
    """Operational failure with a machine-readable partial coverage report."""

    def __init__(self, path, phase, cause):
        super().__init__(f"Cannot analyze protected file {path}: {cause}")
        self.coverage = {"read_errors": int(phase == "read"), "parser_errors": int(phase == "parser")}


def _analyze_single_file(args: Tuple[Path, Path], cache=None) -> Optional[Tuple[str, Dict]]:
    """Helper for concurrent file analysis."""
    root_dir, filepath = args
    phase = "read"
    try:
        rel_path = filepath.relative_to(root_dir).as_posix()
        _check_local(root_dir, filepath)
        try:
            content = filepath.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            content = filepath.read_text(encoding="latin-1")

        cache_key = (
            CodeAnalyzer.detect_language(rel_path),
            hashlib.sha256(content.encode("utf-8")).hexdigest(),
            _ANALYZER_CACHE_VERSION,
        )
        cached = cache.get(rel_path, cache_key) if cache is not None else None
        if cached is not None:
            return rel_path, cached

        phase = "parser"
        analysis = CodeAnalyzer.analyze_file(rel_path, content)
        data = asdict(analysis)
        if cache is not None:
            cache.put(rel_path, cache_key, data)
        return rel_path, data
    except Exception as exc:
        raise AnalysisError(filepath, phase, exc) from exc


def _check_local(root, path):
    if path.is_symlink() or path.resolve() != path or root not in path.parents:
        raise ValueError(f"Unsafe project link: {path}")


def _scan_error(error):
    raise error


def _is_dependency_manifest_path(path: str) -> bool:
    name = PurePosixPath(path).name
    return (
        name in ("package.json", "go.mod", "Cargo.toml")
        or path == "pyproject.toml"
        or (name.startswith("requirements") and name.endswith(".txt"))
    )


class _AnalysisCache:
    """Bounded, process-local cache of derived per-file analysis metadata."""

    def __init__(self, max_entries: int):
        self._max_entries = max_entries
        self._entries = {}
        self._lock = RLock()

    def get(self, path: str, key: tuple) -> Optional[Dict]:
        with self._lock:
            entry = self._entries.get(path)
            if entry is None or entry[0] != key:
                return None
            return deepcopy(entry[1])

    def put(self, path: str, key: tuple, value: Dict) -> None:
        with self._lock:
            if path not in self._entries and len(self._entries) >= self._max_entries:
                return
            self._entries[path] = (key, deepcopy(value))


class SnapshotEngine:
    """Manages creation, storage, and retrieval of architecture snapshots."""

    def __init__(self, root_dir: str, config: Optional[GuardConfig] = None):
        self.root_dir = Path(root_dir).resolve()
        self.config = config or GuardConfig.load_from_file(str(self.root_dir / ".vibeguard.json"))
        self.store_dir = self.root_dir / ".vibeguard"
        self._analysis_cache = _AnalysisCache(_ANALYSIS_CACHE_MAX_ENTRIES)
        self._manifest_files: Set[str] = set()

    def scan_files(self) -> List[Path]:
        """Finds all files in repo matching protected patterns and not ignored."""
        found = []
        if not self.root_dir.is_dir():
            raise ValueError("Project directory unavailable")
        self.discovered = 0
        self._manifest_files = set()
        for root, dirs, files in os.walk(self.root_dir, onerror=_scan_error):
            self.discovered += len(files)
            rel_root = Path(root).relative_to(self.root_dir).as_posix()
            if rel_root == ".":
                rel_root = ""

            # Check directory ignore patterns
            dirs[:] = [
                d for d in dirs
                if not any(
                    fnmatch.fnmatch((Path(rel_root) / d).as_posix(), pat.rstrip("/*"))
                    or fnmatch.fnmatch(d, pat.rstrip("/*"))
                    or fnmatch.fnmatch((Path(rel_root) / d).as_posix() + "/*", pat)
                    or fnmatch.fnmatch(d, pat)
                    for pat in self.config.ignored_paths
                )
            ]

            for directory in dirs:
                _check_local(self.root_dir, Path(root) / directory)
            for file in files:
                rel_path = (Path(rel_root) / file).as_posix()
                # Check if ignored
                if any(
                    fnmatch.fnmatch(rel_path, pat)
                    or fnmatch.fnmatch(file, pat)
                    or any(fnmatch.fnmatch(part, pat.rstrip("/*")) for part in Path(rel_path).parts)
                    for pat in self.config.ignored_paths
                ):
                    continue
                if _is_dependency_manifest_path(rel_path):
                    _check_local(self.root_dir, self.root_dir / rel_path)
                    self._manifest_files.add(rel_path)
                # Check if protected
                if any(fnmatch.fnmatch(file, pat) or fnmatch.fnmatch(rel_path, pat) for pat in self.config.protected_paths):
                    _check_local(self.root_dir, self.root_dir / rel_path)
                    found.append(self.root_dir / rel_path)

        return sorted(found)

    def create_snapshot(
        self,
        file_filter: Optional[Set[str]] = None,
        max_workers: Optional[int] = None,
    ) -> ProjectSnapshot:
        """Analyzes all protected files and creates a snapshot concurrently.
        
        If file_filter is provided, only files whose relative path matches one of the
        paths in file_filter will be analyzed.
        """
        target_files = self.scan_files()
        items_to_analyze: List[Tuple[Path, Path]] = []

        for filepath in target_files:
            try:
                rel_path = filepath.relative_to(self.root_dir).as_posix()
            except ValueError:
                continue
            if file_filter is not None and rel_path not in file_filter:
                continue
            items_to_analyze.append((self.root_dir, filepath))

        files_data: Dict[str, Dict] = {}
        # Concurrently analyze files using ThreadPoolExecutor
        if len(items_to_analyze) <= 4:
            # For very small file counts, process directly without thread overhead
            for item in items_to_analyze:
                res = _analyze_single_file(item, self._analysis_cache)
                if res:
                    files_data[res[0]] = res[1]
        else:
            workers = max_workers or min(32, (os.cpu_count() or 4) * 2)
            with ThreadPoolExecutor(max_workers=workers) as executor:
                results = executor.map(
                    lambda item: _analyze_single_file(item, self._analysis_cache),
                    items_to_analyze,
                )
                for res in results:
                    if res:
                        files_data[res[0]] = res[1]

        snapshot = ProjectSnapshot(
            timestamp=time.time(),
            total_files=len(files_data),
            files=files_data,
            discovered=self.discovered, ignored=self.discovered - len(target_files),
        )
        return snapshot

    def save_baseline(self, snapshot: Optional[ProjectSnapshot] = None) -> Path:
        """Persists current snapshot as the canonical baseline."""
        if snapshot is None:
            snapshot = self.create_snapshot()
        _check_local(self.root_dir, self.store_dir)
        self.store_dir.mkdir(parents=True, exist_ok=True)
        baseline_file = self.store_dir / "baseline.json"
        fd, temporary = tempfile.mkstemp(prefix="baseline-", suffix=".tmp", dir=str(self.store_dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(snapshot.to_dict(), f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary, baseline_file)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return baseline_file

    def load_baseline(self) -> Optional[ProjectSnapshot]:
        """Loads canonical baseline snapshot if exists."""
        baseline_file = self.store_dir / "baseline.json"
        _check_local(self.root_dir, baseline_file)
        if not baseline_file.exists():
            return None
        try:
            with open(baseline_file, "r", encoding="utf-8") as f:
                return load_reference(json.load(f), self.root_dir)
        except (json.JSONDecodeError, OSError, ValueError, KeyError) as exc:
            raise ValueError(f"Cannot read baseline {baseline_file}: {exc}") from exc

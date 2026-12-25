"""Local JavaScript and TypeScript module resolution helpers."""

from pathlib import Path
from typing import Iterable, Optional

NODE_BUILTINS = {
    "assert", "buffer", "child_process", "cluster", "crypto", "dgram", "dns", "domain",
    "events", "fs", "fs/promises", "http", "http2", "https", "net", "os", "path",
    "perf_hooks", "process", "punycode", "querystring", "readline", "repl", "stream",
    "string_decoder", "timers", "tls", "trace_events", "tty", "url", "util", "v8",
    "vm", "wasi", "worker_threads", "zlib",
}

_JS_MODULE_EXTENSIONS = (
    ".ts", ".tsx", ".d.ts", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".json", ".css",
)


def _inside_workspace(path: Path, root: Path) -> Optional[Path]:
    try:
        resolved = path.resolve()
        resolved.relative_to(root)
        return resolved
    except (OSError, ValueError):
        return None


def _candidate_files(target: Path) -> Iterable[Path]:
    yield target
    if not target.suffix:
        for suffix in _JS_MODULE_EXTENSIONS:
            yield Path(str(target) + suffix)
    elif target.suffix == ".js":
        yield Path(str(target)[:-3] + ".ts")
        yield Path(str(target)[:-3] + ".tsx")
    elif target.suffix == ".jsx":
        yield Path(str(target)[:-4] + ".tsx")
    elif target.suffix == ".mjs":
        yield Path(str(target)[:-4] + ".mts")
    elif target.suffix == ".cjs":
        yield Path(str(target)[:-4] + ".cts")


def _resolve_js_local_import(project_root: Path, imp_name: str, source_path: str) -> bool:
    """Check relative imports without following paths outside the project root."""
    root = project_root.resolve()
    specifier_path = imp_name.split("?", 1)[0].split("#", 1)[0]
    source = _inside_workspace(root / source_path, root)
    target = _inside_workspace(source.parent / specifier_path, root) if source else None
    if target is None:
        return False

    for candidate in _candidate_files(target):
        resolved = _inside_workspace(candidate, root)
        if resolved is not None and resolved.is_file():
            return True

    if target.is_dir():
        for suffix in _JS_MODULE_EXTENSIONS:
            index_file = _inside_workspace(target / ("index" + suffix), root)
            if index_file is not None and index_file.is_file():
                return True
    return False

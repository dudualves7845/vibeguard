"""Host-controlled MCP authority and configuration persistence."""
import json
import os
from pathlib import Path
import tempfile

from .git_utils import GitIntegration


class WorkspacePolicy:
    READS = {"vibeguard_check", "vibeguard_validate_code", "vibeguard_get_contracts",
             "vibeguard_get_invariants", "vibeguard_remediate"}
    WRITES = {"vibeguard_baseline", "vibeguard_checkpoint", "vibeguard_rewind"}

    def __init__(self, root, extra, permissions, approve):
        self.roots = {root, *(Path(p).resolve(strict=True) for p in extra)}
        self.allowed = frozenset(permissions or ())
        if not self.allowed.issubset(self.WRITES):
            raise ValueError("Unknown MCP write permission")
        self.approve = approve

    def resolve(self, project):
        root = Path(project).resolve()
        if root not in self.roots or not root.is_dir():
            raise ValueError("Unauthorized MCP project")
        return root

    def permits(self, name):
        if name == "vibeguard_rewind" and not callable(self.approve):
            return False
        return name in self.READS or name in self.allowed

    def authorize(self, name, root, args):
        if not self.permits(name):
            raise ValueError("Unauthorized MCP project or operation")
        if name in self.WRITES:
            store = root / ".vibeguard"
            if store.resolve() != store or store.is_symlink():
                raise ValueError("Unsafe metadata directory")
        if name in ("vibeguard_checkpoint", "vibeguard_rewind"):
            git = GitIntegration(str(root))
            if git.get_git_root() != root:
                raise ValueError("Checkpoint requires authorization at repository root")
            if store.exists():
                for path in store.rglob("*"):
                    if path.is_symlink() or path.resolve() != path:
                        raise ValueError("Unsafe checkpoint metadata")
        if name == "vibeguard_rewind":
            if self.approve is None or self.approve(root, dict(args)) is not True:
                raise ValueError("Independent host approval required for rewind")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate MCP configuration key")
        result[key] = value
    return result


def merge_config(path):
    # Short Windows names and macOS temporary directories may have aliases.
    if any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
           for p in (path, *path.absolute().parents)):
        raise ValueError("Linked MCP configuration")
    path.parent.mkdir(parents=True, exist_ok=True)
    original = path.read_bytes() if path.exists() else None
    data = {} if original is None else json.loads(original.decode("utf-8"), object_pairs_hook=_unique)
    if not isinstance(data, dict) or not isinstance(data.setdefault("mcpServers", {}), dict):
        raise ValueError("Invalid MCP configuration")
    entry = {"command": "vibeguard", "args": ["mcp"]}
    if data["mcpServers"].get("vibeguard") == entry:
        return path
    data["mcpServers"]["vibeguard"] = entry
    payload = (json.dumps(data, indent=2, allow_nan=False) + "\n").encode()
    if original is not None:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name, suffix=".bak", delete=False) as backup:
            backup.write(original)
            backup.flush()
            os.fsync(backup.fileno())
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        if (path.read_bytes() if path.exists() else None) != original:
            raise ValueError("MCP configuration changed during installation")
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)
    return path

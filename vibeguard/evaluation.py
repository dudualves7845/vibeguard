"""Evaluate each interface against the same project and Git index semantics."""

from pathlib import Path
import subprocess
import json
import tempfile
from typing import List, Optional, Tuple

from .config import GuardConfig
from .drift import DriftEngine, DriftReport
from .git_utils import GitIntegration
from .snapshot import ProjectSnapshot, SnapshotEngine, load_reference


def project_git_paths(root: Path, paths: List[str], git_root: Path) -> List[str]:
    """Convert Git-root paths to the selected project, excluding other projects."""
    result = []
    for path in paths:
        try:
            # Do not resolve symlinks: deleted paths and index paths are lexical.
            relative = (git_root / path).relative_to(root)
        except ValueError:
            continue
        result.append(relative.as_posix())
    return result


def evaluate_project(root: Path, config: Optional[GuardConfig] = None,
                     staged: bool = False, diff: bool = False,
                     target_files: Optional[List[str]] = None) -> Tuple[DriftReport, Optional[ProjectSnapshot]]:
    """Use an isolated export of the index for staged source and manifests."""
    root = Path(root).resolve()
    # A staged audit must never consult an unstaged policy file, including while
    # opening the canonical baseline. Missing index policy uses product defaults.
    config = config or (GuardConfig(project_name=root.name or "project") if staged else
                        GuardConfig.load_from_file(str(root / ".vibeguard.json")))
    if not root.is_dir():
        raise ValueError("Project directory unavailable")
    if staged and diff:
        raise ValueError("Choose either staged or diff")
    baseline = None if staged else SnapshotEngine(str(root), config).load_baseline()
    git = GitIntegration(str(root))
    if staged or diff:
        if not git.is_git_repo():
            raise ValueError("Not a git repo: staged/diff checks require a Git repository")
        git_root = git.get_git_root()
        indexed, changed = git._parse_porcelain_v1_status(git_root)
        paths = indexed if staged else changed
        target_files = project_git_paths(root, paths, git_root)
    if staged:
        with tempfile.TemporaryDirectory(prefix="vibeguard-index-") as directory:
            prefix = Path(directory).as_posix() + "/"
            process = subprocess.run(["git", "checkout-index", "--all", "--prefix=" + prefix],
                                     cwd=str(git_root), capture_output=True, text=True)
            if process.returncode:
                raise ValueError("Cannot read Git index: " + process.stderr.strip())
            staged_root = Path(directory).resolve() / root.relative_to(git_root)
            if staged_root.resolve() != staged_root.absolute():
                raise ValueError("Linked staged project directory")
            staged_root.mkdir(parents=True, exist_ok=True)
            staged_config = staged_root / ".vibeguard.json"
            config = GuardConfig.load_from_file(str(staged_config))
            # Protect the approved HEAD contracts even when the index updates them.
            engine = SnapshotEngine(str(staged_root), config)
            candidate = baseline = engine.load_baseline()
            reference_changed = False
            reference = (root.relative_to(git_root) / ".vibeguard/baseline.json").as_posix()

            def read_git(*args):
                return subprocess.run(["git", *args], cwd=str(git_root), capture_output=True, check=True).stdout
            try:
                head = read_git("rev-parse", "--revs-only", "HEAD").strip().decode("ascii")
                if head and read_git("--literal-pathspecs", "ls-tree", head, "--", reference):
                    baseline = load_reference(json.loads(read_git("show", head + ":" + reference)), staged_root)
                    if reference in indexed:
                        # A policy-only change must not silently remove existing contracts.
                        if candidate is None:
                            raise ValueError("Cannot stage removal of the approved baseline")
                        review = DriftEngine(str(staged_root), config).evaluate_snapshot(candidate, baseline)
                        reference_changed = any(f.category == "api_breakage" for f in review.findings)
            except subprocess.CalledProcessError as exc:
                raise RuntimeError("Cannot read Git reference: " + exc.stderr.decode(errors="replace")) from exc
            report = DriftEngine(str(staged_root), config).evaluate(baseline=baseline, target_files=target_files)
            if reference_changed and not report.has_blocking_errors:
                raise ValueError("Staged baseline drops or changes approved contracts")
    else:
        report = DriftEngine(str(root), config).evaluate(baseline=baseline, target_files=target_files)
    return report, baseline

"""Build from tracked sources and exercise the installed CLI outside the checkout."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import venv
import zipfile


def main():
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        subprocess.run(["git", "archive", "--format=zip", "-o", str(tmp / "src.zip"), "HEAD"],
                       cwd=root, check=True)
        with zipfile.ZipFile(tmp / "src.zip") as archive:
            archive.extractall(tmp / "src")
        venv.create(tmp / "env", with_pip=True)
        scripts = tmp / "env" / ("Scripts" if os.name == "nt" else "bin")
        python = str(scripts / ("python.exe" if os.name == "nt" else "python"))
        cli = scripts / ("vibeguard.exe" if os.name == "nt" else "vibeguard")
        pip = [python, "-I", "-m", "pip"]
        subprocess.run(pip + ["install", "--no-cache-dir", "./src"], cwd=tmp, check=True)
        subprocess.run(pip + ["check"], cwd=tmp, check=True)
        assets = Path(subprocess.check_output(
            [python, "-I", "-c", "import vibeguard; print(vibeguard.__file__)"],
            text=True, cwd=tmp).strip()).parent / "ui_assets"
        for name in ("index.html", "style.css", "app.js", "api.js"):
            if not (assets / name).is_file():
                raise FileNotFoundError(assets / name)
        result = subprocess.run([str(cli), "ci", "--project", str(root), "--require-baseline",
                                 "--no-comment-pr", "--no-create-patch", "--json"],
                                cwd=tmp, stdout=subprocess.PIPE, text=True)
        print(result.stdout)
        result.check_returncode()
        report = json.loads(result.stdout)
        if not report["coverage"]["analyzed"] or not report["has_baseline"]:
            sys.exit("Missing audit coverage")


if __name__ == "__main__":
    main()

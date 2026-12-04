"""Write a GitHub source archive from an explicit list of program files."""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
ROOT_FILES = (
    ".gitignore", ".prettierignore", "README.md", "README.en.md", "app.py", "create_launcher.py",
    "desktop.py", "happiness_words.py", "journal_feelings.py", "journal_pdf.py",
    "journal_store.py", "journal_titles.py", "requirements.txt", "run.bat", "run.sh",
    "packaging/archive-source.py", "packaging/build-windows.ps1",
)
ASSET_TYPES = {
    "static": {".css", ".ico", ".js", ".svg"},
    "templates": {".html"},
    "tests": {".py"},
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Path of the source ZIP to create")
    args = parser.parse_args()
    sources = [ROOT / name for name in ROOT_FILES]
    license_file = ROOT / "LICENSE"
    if license_file.is_file():
        sources.append(license_file)
    for directory, suffixes in ASSET_TYPES.items():
        sources.extend(
            path for path in (ROOT / directory).iterdir()
            if path.is_file() and path.suffix in suffixes
        )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.output, "w", compression=ZIP_DEFLATED) as archive:
        for path in sorted(sources):
            if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                raise ValueError(f"Release input is outside the project: {path}")
            archive.write(path, Path("Happy-Moments") / path.relative_to(ROOT))


if __name__ == "__main__":
    main()

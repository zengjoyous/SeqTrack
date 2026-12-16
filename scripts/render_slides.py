"""Build docs/slides.pptx with scripts/build_slides.js and export docs/slides.pdf with LibreOffice."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def main() -> None:
    subprocess.run(["node", str(ROOT / "scripts" / "build_slides.js")], check=True)
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp) / "profile"
        subprocess.run(
            ["soffice", f"-env:UserInstallation=file://{profile}", "--headless", "--convert-to", "pdf",
             "--outdir", tmp, str(DOCS / "slides.pptx")],
            check=True, timeout=180, stdout=subprocess.DEVNULL,
        )
        shutil.copy(Path(tmp) / "slides.pdf", DOCS / "slides.pdf")
    print("render: docs/slides.pptx, docs/slides.pdf")


if __name__ == "__main__":
    main()

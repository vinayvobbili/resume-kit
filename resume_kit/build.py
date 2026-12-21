"""Render a version to .docx and .pdf, then check it hits its page target."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import facts, fillpage, folders
from .content import REPO, content_dir, resolve

RENDER_JS = Path(__file__).with_name("render.js")
CACHE = Path(os.environ.get("RESUME_KIT_CACHE", Path.home() / ".cache" / "resume-kit"))
# Page images are for looking at a build, not keeping, so they stay out of the output folder.
PREVIEWS = CACHE / "previews"
# An installed copy (no checkout) carries render.js's package files in the wheel and installs them into the cache.
PACKAGED_NODE = Path(__file__).with_name("node")
NODE_FILES = ("package.json", "package-lock.json")
INSTALLED_LOCK = "installed-lock.json"  # a copy of the lock, written only once npm has succeeded


MARGIN_PT = 36  # render.js margins: 720 twips on every side
FULL = 0.9  # a last page filled less than this ends in blank space that reads as unfinished
NAME_MAX = 55  # longest PDF file name some application sites take (Phenom refuses longer ones)


class BuildError(RuntimeError):
    pass


@dataclass
class BuildResult:
    version: str
    docx: Path
    pdf: Path
    pages: int
    target: int
    overflow: str  # text past the last allowed page, if any
    fill: float = 1.0  # how far down its usable height the last page's text reaches
    copies: list[Path] = field(default_factory=list)  # where copy_to put the PDF too
    notes: list[str] = field(default_factory=list)  # what passed a check on a condition worth seeing (a cover letter's disclaimers)
    held_back: bool = False  # a build past its page target: written beside the real files as .spill, which were not replaced
    previous: Path | None = None  # the earlier good PDF this build replaced, kept as <name>.prev.pdf
    filed: Path | None = None  # the PDF's copy in the library, for a build into a folder outside it

    @property
    def ok(self) -> bool:
        return self.pages == self.target

    @property
    def lines_over(self) -> int:
        """How many text lines sit past the last allowed page."""
        return sum(1 for line in self.overflow.splitlines() if line.strip())

    @property
    def long_name(self) -> str:
        """Why the PDF's file name is too long to upload everywhere, or "" when it isn't."""
        n = len(self.pdf.name)
        return (f"file name is {n} characters; some application sites refuse names over {NAME_MAX}: "
                "shorten the version's output" if n > NAME_MAX else "")

    def summary(self) -> str:
        line = f"{self.version}: {self.pages} page(s) -> {self.pdf}"
        if self.held_back:
            line = (f"error: {self.version}: {self.pages} pages, target {self.target}: {self.lines_over} line(s) over. "
                    f"The existing {self.pdf.name.removesuffix('.spill.pdf')}.pdf, its .docx and any copy_to copies "
                    f"were NOT replaced.\n  the spilled build is at {self.pdf} (rebuild with --allow-spill to "
                    "replace the real files with it)")
        line += f"\n  previous build kept as {self.previous}" if self.previous else ""
        line += "".join(f"\n  copied to {c}" for c in self.copies)
        line += f"\n  filed in the library as {self.filed}" if self.filed else ""
        line += "".join(f"\n  {n}" for n in self.notes)
        if self.pages > self.target:
            line += f"\n  spills onto page {self.target + 1}:\n    " + self.overflow.strip().replace("\n", "\n    ")
        elif self.pages < self.target:
            line += f"\n  under {self.target} page(s); room to add content"
        elif self.fill < FULL:
            line += f"\n  page {self.pages} is {self.fill:.0%} full; add content so it doesn't end in blank space"
        if self.long_name:
            line += f"\n  {self.long_name}"
        return line


def _need(tool: str, hint: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise BuildError(f"{tool} not found; {hint}")
    return path


def ensure_node_deps() -> Path:
    """Install render.js's Node packages if they are missing, and return the node_modules folder that holds them.

    A checkout installs beside its own package.json. An installed copy installs exactly what the packaged lock
    file lists into resume-kit's cache, with install scripts off, and again when an upgrade changes the lock.
    npm's output is captured: the MCP server's stdout carries the protocol.
    """
    checkout = (REPO / "package-lock.json").is_file()
    home = REPO if checkout else CACHE / "node"
    modules = home / "node_modules"
    if (modules / "docx").is_dir() and (checkout or _same_lock(home)):
        return modules
    npm = _need("npm", "install Node.js")
    if checkout:
        command = [npm, "install"]
    else:
        home.mkdir(parents=True, exist_ok=True)
        (home / INSTALLED_LOCK).unlink(missing_ok=True)
        for name in NODE_FILES:
            shutil.copyfile(PACKAGED_NODE / name, home / name)
        command = [npm, "ci", "--ignore-scripts"]
    try:
        subprocess.run([*command, "--no-audit", "--no-fund"], cwd=home, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as e:
        raise BuildError(f"npm could not install render.js's packages in {home}:\n{e.stderr}") from None
    if not checkout:
        shutil.copyfile(home / "package-lock.json", home / INSTALLED_LOCK)
    return modules


def _same_lock(home: Path) -> bool:
    """Whether the last install that finished used the packaged lock file; a killed or failed one runs again."""
    done = home / INSTALLED_LOCK
    return done.is_file() and done.read_bytes() == (PACKAGED_NODE / "package-lock.json").read_bytes()


def render_docx(doc, out: Path) -> None:
    modules = ensure_node_deps()
    node = _need("node", "install Node.js")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(doc.to_render_json(), f, ensure_ascii=False)
    try:
        subprocess.run([node, str(RENDER_JS), f.name, str(out)], check=True, capture_output=True, text=True,
                       env={**os.environ, "NODE_PATH": str(modules)})
    except subprocess.CalledProcessError as e:
        raise BuildError(f"render.js failed:\n{e.stderr}") from None
    finally:
        os.unlink(f.name)


def to_pdf(docx: Path) -> Path:
    soffice = _need("soffice", "brew install --cask libreoffice")
    # A profile of its own: two builds at once on the shared profile make the second soffice exit 1.
    with tempfile.TemporaryDirectory(prefix="resume-kit-lo-") as profile:
        subprocess.run([soffice, f"-env:UserInstallation={Path(profile).as_uri()}", "--headless",
                        "--convert-to", "pdf", "--outdir", str(docx.parent), str(docx)],
                       check=True, capture_output=True)
    return docx.with_suffix(".pdf")


def page_count(pdf: Path) -> int:
    out = subprocess.run([_need("pdfinfo", "brew install poppler"), str(pdf)],
                         check=True, capture_output=True, text=True).stdout
    return int(re.search(r"^Pages:\s+(\d+)", out, re.MULTILINE).group(1))


def page_text(pdf: Path, first: int, last: int | None = None) -> str:
    return subprocess.run([_need("pdftotext", "brew install poppler"), "-layout", "-f", str(first),
                           "-l", str(last or first), str(pdf), "-"], check=True, capture_output=True, text=True).stdout


def fill(bbox_xml: str) -> float:
    """How far down the usable height (inside the margins) a page's text reaches, from `pdftotext -bbox-layout`."""
    height = float(re.search(r'<page width="[\d.]+" height="([\d.]+)"', bbox_xml).group(1))
    bottoms = [float(y) for y in re.findall(r'<block [^>]*yMax="([\d.]+)"', bbox_xml)]
    return (max(bottoms) - MARGIN_PT) / (height - 2 * MARGIN_PT) if bottoms else 0.0


def last_page_fill(pdf: Path, page: int) -> float:
    return fill(subprocess.run([_need("pdftotext", "brew install poppler"), "-bbox-layout", "-f", str(page),
                                "-l", str(page), str(pdf), "-"], check=True, capture_output=True, text=True).stdout)


def _put(src: Path, dest: Path, move: bool = False) -> Path:
    """Put src at dest all at once: a reader sees the old file or the new one, never half of it."""
    part = dest.with_name(f".{dest.name}.part")
    try:
        shutil.copy2(src, part)
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)
    if move:
        src.unlink()
    return dest


def _good(pdf: Path, target: int) -> bool:
    try:
        return page_count(pdf) <= target
    except (subprocess.CalledProcessError, AttributeError):  # not a readable PDF
        return False


def _publish(result: BuildResult, final_docx: Path, allow_spill: bool, in_library: bool = False,
             sent: str = "") -> None:
    """Move a finished build from its temp folder to its real names. One that spills past its page target goes
    beside them as <name>.spill.* instead, unless allow_spill; the one it replaces is kept as <name>.prev.*
    (only a PDF within its target, so a bad build never pushes the last good one out), beside it, or in the
    library in _prev/. In the library's day folder of the day it was applied with (`sent`), the first file a
    rebuild replaces is also kept as <name>.applied.*, which later rebuilds leave alone."""
    stem, folder = final_docx.stem, final_docx.parent
    earlier = folder / folders.PREV if in_library else folder
    spill = result.pages > result.target
    if spill and not allow_spill:
        suffix, result.held_back = ".spill", True
    else:
        suffix = ""
        for ext in (".docx", ".pdf"):  # a good build clears the spilled one an earlier build left
            (folder / f"{stem}.spill{ext}").unlink(missing_ok=True)
        old = folder / f"{stem}.pdf"
        if old.exists() and _good(old, result.target):
            earlier.mkdir(exist_ok=True)
            as_applied = in_library and sent == folder.name and not (earlier / f"{stem}.applied.pdf").exists()
            for ext in (".pdf", ".docx"):
                if (folder / f"{stem}{ext}").exists():
                    _put(folder / f"{stem}{ext}", earlier / f"{stem}.prev{ext}")
                    if as_applied:
                        _put(folder / f"{stem}{ext}", earlier / f"{stem}.applied{ext}")
            result.previous = earlier / f"{stem}.prev.pdf"
        if spill:
            result.notes.append(f"WARNING: --allow-spill: {stem} is {result.pages} pages, target {result.target}; "
                                "the files were replaced with this spilled build")
    result.docx = _put(result.docx, folder / f"{stem}{suffix}.docx", move=True)
    result.pdf = _put(result.pdf, folder / f"{stem}{suffix}.pdf", move=True)


def _file(result: BuildResult, folder: Path, allow_spill: bool, sent: str) -> Path:
    """Put a copy of a build made elsewhere into its library day folder, under the same rules as a build there."""
    stem = result.docx.stem.removesuffix(".spill")
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".resume-kit-", dir=folder) as tmp:
        copy = replace(result, docx=Path(tmp) / f"{stem}.docx", pdf=Path(tmp) / f"{stem}.pdf", notes=[],
                       held_back=False, previous=None)
        shutil.copy2(result.docx, copy.docx)
        shutil.copy2(result.pdf, copy.pdf)
        _publish(copy, folder / f"{stem}.docx", allow_spill, in_library=True, sent=sent)
    return copy.pdf


def build(version: str, out_dir: Path | None = None, enforce_facts: bool = True,
          content: Path | None = None, as_sent: bool = False, allow_spill: bool = False,
          copy: bool = True, fill: bool = True) -> BuildResult:
    """Render a version. A build is a copy to send, so a version already applied with is held to every
    guardrail, the ones added since it was sent too (see facts.check); `as_sent` re-renders it as it was sent,
    without those.

    Nothing already in out_dir (or a copy_to folder) is replaced until the new build has rendered, passed the
    fact checks and hit its page target. One that spills past it is written as <name>.spill.pdf beside them and
    comes back with held_back set, unless allow_spill. The build it replaces is kept as <name>.prev.pdf (in the
    library, in the day's _prev/).
    A last page short of full gets roomier spacing so it doesn't end in a blank band (fillpage.py); fill=False
    (or `fill: false` in a version) leaves the spacing alone.
    copy=False leaves the copy_to folders alone (a trial build into a scratch folder: another tool reading a
    copy, such as a fit scorer keyed to the file's bytes, never sees it).

    Without out_dir it goes to folders.default_out. With a library (folders.py), a build into its root, a company
    folder or a day in one lands in the company's folder for today, and one into a folder outside it is filed there
    too, unless copy is False.

    A project with a line of its own is taken out of the "Also:" line first (facts.trim_also), with a note,
    unless as_sent."""
    content = content or content_dir()
    spec = resolve(version, content)
    trimmed: list[str] = []
    if not as_sent:
        spec.open_source, trimmed = facts.trim_also(spec.open_source)
    if enforce_facts and (problems := facts.check(spec, content, reuse=not as_sent)):
        applied = spec.meta.get("applied")
        why = (f"\n{version} was sent on {applied}, before these rules: a copy to send again must pass them. "
               "Fix it (and set applied: to the new day), draft a new version, or re-render it as it was sent "
               "(--as-sent)." if applied and not as_sent and not facts.check(spec, content) else "")
        raise BuildError(f"{version} fails fact checks:\n  " + "\n  ".join(problems) + why)
    out_dir = Path(out_dir) if out_dir else folders.default_out(content)
    lib = folders.load(content)
    company = (lib.folder(f"{spec.output}.pdf", version) or folders.GENERIC) if lib else ""
    slot = lib.slot(out_dir) if lib else None
    if slot is not None:
        out_dir = lib.root / (slot or company) / folders.today()
    inside = bool(lib) and lib.contains(out_dir)
    sent = str(spec.meta.get("applied") or "")[:10]
    final = out_dir / f"{spec.output}.docx"
    final.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".resume-kit-", dir=final.parent) as tmp:  # same filesystem: the move is atomic
        result = typeset(spec, version, Path(tmp) / final.name, spec.pages)
        if fill and spec.fill:
            result = fillpage.fill_last_page(spec, version, Path(tmp) / final.name, spec.pages, result)
        _publish(result, final, allow_spill, in_library=inside, sent=sent)
    result.notes += trimmed
    if copy and lib and not inside:
        result.filed = _file(result, lib.root / company / folders.today(), allow_spill, sent)
    if copy and not result.held_back:
        for target in spec.meta.get("copy_to", []):
            dest = Path(target).expanduser()
            dest.mkdir(parents=True, exist_ok=True)
            result.copies.append(_put(result.pdf, dest / result.pdf.name))
    return result


def typeset(doc, name: str, docx: Path, target: int) -> BuildResult:
    """Render anything with a to_render_json() (a resume Spec, a cover letter) to `docx` and its PDF, and
    count the pages against `target`."""
    docx.parent.mkdir(parents=True, exist_ok=True)
    render_docx(doc, docx)
    pdf = to_pdf(docx)
    pages = page_count(pdf)
    overflow = page_text(pdf, target + 1, pages) if pages > target else ""
    return BuildResult(name, docx, pdf, pages, target, overflow, last_page_fill(pdf, pages))


def preview(pdf: Path, out_dir: Path | None = None, dpi: int = 80) -> list[Path]:
    """Render each page to JPEG (in the preview cache by default); returns the image paths."""
    out_dir = out_dir or PREVIEWS
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob(f"{pdf.stem}-*.jpg"):  # a longer earlier build would leave extra pages
        old.unlink()
    prefix = out_dir / pdf.stem
    subprocess.run([_need("pdftoppm", "brew install poppler"), "-jpeg", "-r", str(dpi), str(pdf), str(prefix)],
                   check=True)
    return sorted(out_dir.glob(f"{pdf.stem}-*.jpg"))

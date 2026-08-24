#!/usr/bin/env python3
"""Create Danish M4B audiobooks from EPUB files."""

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET


PROJECT_DIR = Path(__file__).resolve().parent
VENV_DIR = PROJECT_DIR / ".venv"
CHUNK_SIZE = 3_500
BLOCK_TAGS = {
    "p", "div", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6", "li", "br", "tr",
}


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.ignored_depth += 1
        elif not self.ignored_depth and tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.ignored_depth:
            self.ignored_depth -= 1
        elif not self.ignored_depth and tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.ignored_depth:
            self.parts.append(data)

    def text(self):
        return "\n".join(
            line.strip() for line in "".join(self.parts).splitlines() if line.strip()
        )


def run(command, show=True, **kwargs):
    if show:
        print("+", " ".join(map(str, command)))
    subprocess.run(command, check=True, **kwargs)


def install_dependencies():
    venv_python = VENV_DIR / "bin" / "python"
    pip = VENV_DIR / "bin" / "pip"
    venv_ready = venv_python.exists() and pip.exists()
    if not venv_ready:
        if VENV_DIR.exists():
            shutil.rmtree(VENV_DIR)
        try:
            run([sys.executable, "-m", "venv", str(VENV_DIR)])
        except subprocess.CalledProcessError as error:
            raise RuntimeError(
                f"Install python{sys.version_info.major}.{sys.version_info.minor}-venv, then rerun."
            ) from error

    if not shutil.which("ffmpeg"):
        if not shutil.which("apt-get"):
            raise RuntimeError("Install ffmpeg with your distribution's package manager, then rerun.")
        run(["sudo", "apt-get", "install", "-y", "ffmpeg"])

    edge_tts = VENV_DIR / "bin" / "edge-tts"
    if not edge_tts.exists():
        run([str(pip), "install", "--upgrade", "pip", "edge-tts"])
    return edge_tts


def epub_chapters(epub_path):
    with zipfile.ZipFile(epub_path) as epub:
        container = ET.fromstring(epub.read("META-INF/container.xml"))
        rootfile = next(
            element for element in container.iter() if element.tag.endswith("rootfile")
        )
        opf_path = PurePosixPath(rootfile.attrib["full-path"])
        opf = ET.fromstring(epub.read(str(opf_path)))

        manifest = {}
        spine = []
        for element in opf.iter():
            if element.tag.endswith("item"):
                manifest[element.attrib.get("id")] = element.attrib.get("href", "")
            elif element.tag.endswith("itemref"):
                spine.append(element.attrib.get("idref"))

        chapters = []
        for item_id in spine:
            href = manifest.get(item_id, "")
            if not href.lower().endswith((".xhtml", ".html", ".htm")):
                continue
            chapter_path = str(opf_path.parent / PurePosixPath(href))
            try:
                source = epub.read(chapter_path).decode("utf-8")
            except KeyError:
                continue
            parser = TextExtractor()
            parser.feed(source)
            text = parser.text()
            if text:
                chapters.append(text)
        return chapters


def chunks(text):
    while text:
        if len(text) <= CHUNK_SIZE:
            yield text
            return
        split_at = max(text.rfind(mark, 0, CHUNK_SIZE) for mark in ".!?\n")
        if split_at < CHUNK_SIZE // 2:
            split_at = text.rfind(" ", 0, CHUNK_SIZE)
        if split_at <= 0:
            split_at = CHUNK_SIZE
        yield text[: split_at + 1].strip()
        text = text[split_at + 1 :].strip()


def progress(label, completed, total, started_at):
    width = 30
    fraction = completed / total
    filled = int(width * fraction)
    elapsed = int(time.monotonic() - started_at)
    bar = "#" * filled + "-" * (width - filled)
    print(
        f"\r{label}: [{bar}] {completed}/{total} ({fraction:.0%}) "
        f"elapsed {elapsed // 60}:{elapsed % 60:02d}",
        end="",
        flush=True,
    )


def narrate(command, label, completed, total, started_at):
    with subprocess.Popen(command, stdout=subprocess.DEVNULL) as process:
        while process.poll() is None:
            progress(label, completed, total, started_at)
            time.sleep(1)
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, command)


def make_audiobook(epub_path, edge_tts, voice, output_dir):
    output_path = output_dir / f"{epub_path.stem}.m4b"
    if output_path.exists():
        print(f"Skipping existing audiobook: {output_path.name}")
        return

    sections = [
        (chapter_number, chunk)
        for chapter_number, chapter in enumerate(epub_chapters(epub_path), start=1)
        for chunk in chunks(chapter)
    ]
    if not sections:
        raise RuntimeError(f"No readable text found in {epub_path.name}")

    with tempfile.TemporaryDirectory(prefix="epub-audio-") as temp_dir:
        temp_dir = Path(temp_dir)
        audio_files = []
        chunk_counts = {}
        started_at = time.monotonic()
        for completed, (chapter_number, chunk) in enumerate(sections, start=1):
            chunk_counts[chapter_number] = chunk_counts.get(chapter_number, 0) + 1
            audio_path = temp_dir / (
                f"{chapter_number:03d}-{chunk_counts[chapter_number]:03d}.mp3"
            )
            narrate([
                str(edge_tts), "--voice", voice, "--text", chunk,
                "--write-media", str(audio_path),
            ], epub_path.stem, completed - 1, len(sections), started_at)
            audio_files.append(audio_path)
            progress(epub_path.stem, completed, len(sections), started_at)
        print()

        concat_file = temp_dir / "files.txt"
        concat_file.write_text(
            "".join(f"file '{path}'\n" for path in audio_files),
            encoding="utf-8",
        )
        run([
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file),
            "-c:a", "aac", "-b:a", "64k", "-metadata", f"title={epub_path.stem}",
            str(output_path),
        ])
        print(f"Created: {output_path}")


def main(book_path, output_dir, voice):
    book_path = book_path.expanduser()
    if book_path.is_file():
        epub_files = [book_path]
    elif book_path.is_dir():
        epub_files = sorted(book_path.glob("*.epub"))
    else:
        raise RuntimeError(f"Book path does not exist: {book_path}")
    if not epub_files:
        raise RuntimeError(f"No EPUB files found in {book_path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    edge_tts = install_dependencies()
    for epub_path in epub_files:
        make_audiobook(epub_path, edge_tts, voice, output_dir)


def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "book_path",
        type=Path,
        help="EPUB file or directory containing EPUB files",
    )
    parser.add_argument("--output-dir", type=Path, default=PROJECT_DIR / "audiobooks")
    parser.add_argument("--voice", default="da-DK-ChristelNeural")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_arguments()
    main(args.book_path, args.output_dir, args.voice)

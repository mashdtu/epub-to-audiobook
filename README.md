# EPUB to Audiobook

Creates danish `.m4b` audiobooks from an EPUB file or a directory of EPUBs.

Run:

```bash
cd /home/mqsh/Projects/epub-to-audiobook
python3 epub-to-audiobook.py "/home/mqsh/Documents/Books/Simone de Beauvoir - Det Andet Køn"
```

To convert another EPUB or a directory of EPUBs:

```bash
python3 epub-to-audiobook.py /path/to/book.epub
python3 epub-to-audiobook.py /path/to/books/
```

On its first run, the script installs `ffmpeg` (if needed), creates an isolated python environment, and installs Edge TTS. It writes the finished audiobooks to `audiobooks/`.

Use danish male voice instead:

```bash
python3 epub-to-audiobook.py --voice da-DK-JeppeNeural /path/to/book.epub
```

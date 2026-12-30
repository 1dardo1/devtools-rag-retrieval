"""The pages of the corpus: which they are, their licences and how they are read.

`corpus.json` lists them. Their text is not committed: it is converted when it is
loaded, and its SHA-256 says whether it is still the text that was pinned.
"""

import hashlib
import json
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from email.message import Message
from http.client import HTTPException
from pathlib import Path
from typing import IO

from html_to_markdown import ContentNotFoundError, to_markdown

MANIFEST = Path(__file__).with_name("corpus.json")
_TIMEOUT_SECONDS = 30
_MAX_PAGE_BYTES = 10_000_000
# A site knows who asks; nothing about who runs this.
_USER_AGENT = "devtools-rag-corpus-loader"


class CorpusError(Exception):
    """A page cannot be taken into the corpus as the manifest describes it."""


@dataclass(frozen=True)
class Library:
    """What the pages of one library share."""

    version: str
    licence: str
    # The element that holds a page's text: its tag, and its class or id.
    content: tuple[str, str]
    licence_url: str = ""
    # Whose the pages are, as their licence words it.
    copyright_notice: str = ""
    # False when no licence lets the pages be stored and served to others.
    reusable: bool = True
    dropped_languages: tuple[str, ...] = ()


@dataclass(frozen=True)
class Page:
    """One page, and the part of it that is wanted."""

    url: str
    library: str
    doc_type: str
    # Headings, as converted: the text runs from one to just before the other.
    start_at: str = ""
    stop_before: str = ""
    sha256: str = ""


@dataclass(frozen=True)
class Manifest:
    """The libraries and the pages."""

    libraries: dict[str, Library]
    pages: tuple[Page, ...]


@dataclass(frozen=True)
class Document:
    """A page converted and ready to upload."""

    page: Page
    library: Library
    text: str
    sha256: str

    @property
    def changed(self) -> bool:
        """Say whether this is not the text that was pinned."""
        return self.sha256 != self.page.sha256


def load(path: Path) -> Manifest:
    """Read a manifest."""
    data = json.loads(path.read_text(encoding="utf-8"))
    libraries = {
        name: Library(
            **{
                **fields,
                "content": tuple(fields["content"]),
                "dropped_languages": tuple(fields.get("dropped_languages", ())),
            }
        )
        for name, fields in data["libraries"].items()
    }
    return Manifest(libraries, tuple(Page(**fields) for fields in data["pages"]))


def save(manifest: Manifest, path: Path) -> None:
    """Write a manifest, one page to a line."""
    libraries = ",\n".join(
        f"    {json.dumps(name)}: {json.dumps(asdict(library))}"
        for name, library in manifest.libraries.items()
    )
    pages = ",\n".join(
        "    " + json.dumps({k: v for k, v in asdict(page).items() if v})
        for page in manifest.pages
    )
    path.write_text(
        f'{{\n  "libraries": {{\n{libraries}\n  }},\n  "pages": [\n{pages}\n  ]\n}}\n',
        encoding="utf-8",
    )


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A page that moved is reported, not followed."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: Message,
        newurl: str,
    ) -> None:
        """Leave the redirect as the error status it is."""


def fetch(url: str) -> str:
    """Download a page."""
    if not url.startswith("https://"):
        msg = f"only https pages are read: {url}"
        raise CorpusError(msg)
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})  # noqa: S310
    try:
        opener = urllib.request.build_opener(_NoRedirects)
        with opener.open(request, timeout=_TIMEOUT_SECONDS) as response:
            content: bytes = response.read(_MAX_PAGE_BYTES + 1)
    except (OSError, HTTPException) as error:
        msg = f"could not fetch {url}: {type(error).__name__}"
        if isinstance(error, urllib.error.HTTPError):
            msg = f"could not fetch {url}: status {error.code}"
        raise CorpusError(msg) from error
    if len(content) > _MAX_PAGE_BYTES:
        msg = f"{url} is larger than {_MAX_PAGE_BYTES} bytes"
        raise CorpusError(msg)
    return content.decode("utf-8", errors="replace")


def prepare(
    manifest: Manifest, download: Callable[[str], str] = fetch
) -> Sequence[Document]:
    """Download and convert every page of the manifest."""
    return [
        _prepare(manifest.libraries[p.library], p, download) for p in manifest.pages
    ]


def _prepare(library: Library, page: Page, download: Callable[[str], str]) -> Document:
    dropped = frozenset(library.dropped_languages)
    try:
        text = to_markdown(download(page.url), library.content, dropped)
    except ContentNotFoundError as error:
        msg = f"{page.url}: {error}"
        raise CorpusError(msg) from error
    text = _cut(text, page)
    if not text.strip():
        msg = f"{page.url}: no text"
        raise CorpusError(msg)
    digest = hashlib.sha256(text.encode()).hexdigest()
    return Document(page, library, text, digest)


def _cut(text: str, page: Page) -> str:
    """Keep the page's title and the sections the manifest asks for."""
    lines = text.split("\n")

    def index(heading: str) -> int:
        for number, line in enumerate(lines):
            if line == heading or line.startswith(f"{heading} "):
                return number
        msg = f"{page.url}: no heading {heading!r}"
        raise CorpusError(msg)

    end = index(page.stop_before) if page.stop_before else len(lines)
    start = index(page.start_at) if page.start_at else 0
    titled = start and lines[0].startswith("# ")
    title = lines[:2] if titled else []
    return "\n".join([*title, *lines[start:end]]).rstrip() + "\n"

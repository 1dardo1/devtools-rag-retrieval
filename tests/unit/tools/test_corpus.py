import hashlib
import io
import json
from collections.abc import Callable
from pathlib import Path

import corpus
import pytest
from corpus import Manifest, Page, prepare

PAGE = (
    "<article class='md-content__inner'><h1>Guide</h1><h2>2.0</h2><p>new</p>"
    "<h2>1.0</h2><p>old</p><h2>0.9</h2><p>older</p></article>"
)


def _page(**changes: object) -> Page:
    fields: dict[str, object] = {
        "url": "https://docs.example/guide/",
        "library": "lib",
        "doc_type": "how_to",
    }
    return Page(**{**fields, **changes})  # type: ignore[arg-type]


def _manifest(*pages: Page) -> Manifest:
    library = corpus.Library("1.0", "MIT", ("article", "md-content__inner"))
    return Manifest({"lib": library}, pages)


def _serving(html: str) -> Callable[[str], str]:
    return lambda _url: html


def test_a_page_is_converted_and_compared_with_its_pin() -> None:
    pinned = prepare(_manifest(_page()), _serving(PAGE))[0]
    again = prepare(_manifest(_page(sha256=pinned.sha256)), _serving(PAGE))[0]
    assert pinned.text.startswith("# Guide\n")
    assert pinned.sha256 == hashlib.sha256(pinned.text.encode()).hexdigest()
    assert (pinned.changed, again.changed) == (True, False)


def test_a_long_page_can_be_cut_to_the_sections_wanted() -> None:
    page = _page(start_at="## 1.0", stop_before="## 0.9")
    text = prepare(_manifest(page), _serving(PAGE))[0].text
    assert text == "# Guide\n\n## 1.0\n\nold\n"


def test_what_comes_before_a_later_title_is_not_kept() -> None:
    page = PAGE.replace("<h1>", "<p>An advert</p><h1>")
    text = prepare(_manifest(_page(start_at="# Guide")), _serving(page))[0].text
    assert text.startswith("# Guide\n")


@pytest.mark.parametrize("field", ["start_at", "stop_before"])
def test_a_cut_at_a_heading_that_is_gone_is_refused(field: str) -> None:
    with pytest.raises(corpus.CorpusError, match="heading"):
        prepare(_manifest(_page(**{field: "## 7.0"})), _serving(PAGE))


def test_a_page_without_text_is_refused() -> None:
    empty = "<article class='md-content__inner'></article>"
    with pytest.raises(corpus.CorpusError, match="no text"):
        prepare(_manifest(_page()), _serving(empty))


def test_the_manifest_is_written_and_read_back(tmp_path: Path) -> None:
    path = tmp_path / "corpus.json"
    manifest = _manifest(_page(sha256="ab", stop_before="## 0.9"))
    corpus.save(manifest, path)
    assert corpus.load(path) == manifest
    assert len(json.loads(path.read_text())["pages"]) == 1


def test_the_committed_manifest_holds_every_source_the_questions_need() -> None:
    manifest = corpus.load(corpus.MANIFEST)
    urls = [page.url for page in manifest.pages]
    assert len(urls) == len(set(urls)) == 45
    assert all(url.startswith("https://") for url in urls)
    assert all(len(page.sha256) == 64 for page in manifest.pages)
    assert all(library.licence for library in manifest.libraries.values())


def test_a_fetch_refuses_anything_but_https() -> None:
    with pytest.raises(corpus.CorpusError, match="https"):
        corpus.fetch("file:///etc/passwd")


def test_every_library_says_whose_copyright_its_pages_are() -> None:
    manifest = corpus.load(corpus.MANIFEST)
    for library in manifest.libraries.values():
        assert library.copyright_notice
        assert library.licence_url.startswith("https://")


@pytest.mark.parametrize(("size", "accepted"), [(10, True), (11, False)])
def test_a_page_too_large_is_refused_not_cut(
    monkeypatch: pytest.MonkeyPatch, size: int, accepted: bool
) -> None:
    class Opener:
        def open(self, _request: object, timeout: float) -> io.BytesIO:
            return io.BytesIO(b"x" * size)

    monkeypatch.setattr("urllib.request.build_opener", lambda *_: Opener())
    monkeypatch.setattr(corpus, "_MAX_PAGE_BYTES", 10)
    if accepted:
        assert corpus.fetch("https://docs.example/") == "x" * size
    else:
        with pytest.raises(corpus.CorpusError, match="larger"):
            corpus.fetch("https://docs.example/")

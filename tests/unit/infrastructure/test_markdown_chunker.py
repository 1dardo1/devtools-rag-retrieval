import pytest

from rag_retrieval.infrastructure.markdown_chunker import MarkdownChunker

FENCED_BLOCKS = {
    "backticks": "```python\nfirst = 1\n\n# not a heading\nsecond = 2\n```",
    "tildes": "~~~\n```\n\nstill code\n~~~",
    "longer_fence": "````md\n```\n\ninner\n```\n````",
    "quoted": "> ```\n> quoted = 1\n>\n> quoted = 2\n> ```",
    "indented": "- item\n\n        ```\n        indented = 1\n\n        ```",
    "on_a_list_marker": "1. ```bash\n   uv sync\n\n   uv run pytest\n   ```",
    "quote_marker_inside": "```\n> ```\n\nstill code\n```",
    "closer_with_text": "```\n``` not a closer\n\nstill code\n```",
    "unclosed": "```\nopen = 1\n\n# still code",
}


def chunk(text: str, limit: int = 1500) -> list[str]:
    return list(MarkdownChunker(max_characters=limit).split(text))


@pytest.mark.parametrize("fenced", FENCED_BLOCKS.values(), ids=list(FENCED_BLOCKS))
def test_a_fenced_block_is_whole_in_exactly_one_chunk(fenced: str) -> None:
    code = fenced.removeprefix("- item\n\n")
    text = f"# Title\n\nBefore.\n\n{fenced}"

    chunks = chunk(text, limit=20)

    assert len([c for c in chunks if code in c]) == 1


def test_no_line_of_content_is_lost_or_reordered() -> None:
    body = [f"line {n}" for n in range(40)]
    text = "\n".join(body[:20]) + "\n\n" + "\n\n".join(body[20:])

    chunks = chunk(text, limit=30)

    assert [line for c in chunks for line in c.split("\n") if line] == body


@pytest.mark.parametrize("text", ["", "   ", "\n\n \n"])
def test_blank_text_gives_no_chunks(text: str) -> None:
    assert chunk(text) == []


def test_two_runs_give_the_same_chunks() -> None:
    text = "# A\n\none\n\n```\ncode\n```\n\n## B\n\ntwo"

    assert chunk(text, limit=10) == chunk(text, limit=10)


def test_each_chunk_starts_with_its_heading_path() -> None:
    text = "intro\n# Models\n## Validators ##\none\n## Fields\ntwo\n# Other\nx"

    assert chunk(text) == [
        "intro",
        "Models > Validators\n\none",
        "Models > Fields\n\ntwo",
        "Other\n\nx",
    ]


def test_a_heading_with_nothing_under_it_is_not_lost() -> None:
    assert chunk("# A\n## Empty\n## Full\ntext\n# Last") == [
        "A > Empty",
        "A > Full\n\ntext",
        "Last",
    ]


def test_a_backtick_line_with_more_backticks_is_not_a_fence() -> None:
    assert chunk("```inline``` code\n# Next\ntext") == [
        "```inline``` code",
        "Next\n\ntext",
    ]


def test_blocks_are_packed_up_to_the_limit_path_included() -> None:
    text = "# Head\n\naaaa\n\nbbbb\n\ncccc"

    assert chunk(text, limit=16) == ["Head\n\naaaa\n\nbbbb", "Head\n\ncccc"]


def test_the_sentence_introducing_an_example_moves_with_it() -> None:
    text = "An earlier paragraph.\n\nFor example:\n\n```\nx = 1\n```"

    assert chunk(text, limit=40) == [
        "An earlier paragraph.",
        "For example:\n\n```\nx = 1\n```",
    ]


def test_a_long_paragraph_is_cut_only_at_line_ends() -> None:
    assert chunk("aaaa\nbbbb\ncccc\n" + "d" * 30, limit=10) == [
        "aaaa\nbbbb",
        "cccc",
        "d" * 30,
    ]


def test_windows_line_endings_are_read_as_line_ends() -> None:
    assert chunk("# A\r\n```\r\nx\r\n```\r\n") == ["A\n\n```\nx\n```"]


def test_the_limit_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        MarkdownChunker(max_characters=0)


def test_a_heading_without_a_title_adds_nothing() -> None:
    assert chunk("#\n") == []

import time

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


def holds_whole(text: str, block: str) -> bool:
    """Whether the block is in exactly one chunk when chunks are tiny."""
    return len([c for c in chunk(text, limit=20) if block in c]) == 1


def test_a_marker_indented_past_the_opener_does_not_close_the_fence() -> None:
    fenced = '```python\nx = """\n    ```\n"""\n# set up the client\nrun()\n```'

    assert chunk(fenced, limit=20) == [fenced]


def test_a_fence_in_a_list_item_ends_with_the_item() -> None:
    later = "```\none\n\n# two\n\nthree\n```"

    assert holds_whole(f"- ```\n  a\n\ntext\n\n{later}", later)


def test_a_fence_in_a_quote_ends_with_the_quote() -> None:
    later = "> ```\n> one\n\n> two\n> ```"
    # The blank line without `>` ends the quote, so this is two blocks of code.

    chunks = chunk(f"> ```\n> a\n\ntext\n\n{later}\n\n```\nb\n\nc\n```", limit=20)

    assert "```\nb\n\nc\n```" in chunks


def test_a_fence_after_a_quote_inside_a_list_item_is_seen() -> None:
    fenced = "- > ```\n  > one\n  >\n  > two\n  > ```"

    assert holds_whole(fenced, fenced)


def test_a_fence_after_two_list_markers_is_seen() -> None:
    fenced = "- - ```\n    one\n\n    # two\n\n    three\n    ```"

    assert holds_whole(f"{fenced}\n\nprose", fenced)


def test_a_fence_marker_inside_an_html_comment_is_not_a_fence() -> None:
    fenced = "```\none\n\ntwo\n```"

    assert holds_whole(f"<!--\n```\n-->\n\n{fenced}", fenced)


def test_a_marker_in_indented_code_does_not_swallow_a_later_fence() -> None:
    fenced = "```\none\n\ntwo\n```"

    assert holds_whole(f"text\n\n    ```\n\ntext\n\n{fenced}", fenced)


def test_a_fence_indented_under_an_admonition_stays_whole() -> None:
    fenced = "    ```python\n    one = 1\n\n    # two\n    ```"

    assert holds_whole(f"!!! note\n\n{fenced}", fenced)


def test_a_fence_on_a_list_marker_under_an_admonition_stays_whole() -> None:
    fenced = "    - ```\n      one\n\n      two\n      ```"

    assert holds_whole(f"!!! note\n\n{fenced}", fenced)


@pytest.mark.parametrize(
    "opening",
    ["- item\n\n  ```", "1. a\nlazy line\n\n   ```", "> - a\n>\n>   ```"],
    ids=["continued_item", "after_a_lazy_line", "item_in_a_quote"],
)
def test_a_fence_inside_a_container_stays_whole(opening: str) -> None:
    prefix = opening.rsplit("\n", 1)[1].removesuffix("```")
    fenced = "\n".join(
        [
            f"{prefix}```",
            f"{prefix}one",
            prefix.rstrip(),
            f"{prefix}two",
            f"{prefix}```",
        ]
    )
    text = opening.removesuffix(f"{prefix}```") + fenced

    assert holds_whole(text, fenced)


def test_an_indented_marker_under_a_paragraph_leaves_the_paragraph_open() -> None:
    # The `-` underlines a heading here, so the fence after it is at the top level.
    fenced = "```\none\n\ntwo\n```"
    text = "text\n      ```\n-\n  ```\n  a\n  ```\n\n" + fenced

    assert holds_whole(text, fenced)


def test_a_lazy_line_that_looks_like_an_underline_keeps_the_list_open() -> None:
    later = "```\none\n\ntwo\n```"
    text = f"- item\n===\n===\n   ```\n===\n\n{later}"

    assert holds_whole(text, later)


@pytest.mark.parametrize(
    "before",
    [
        "> <!--",
        "<!-- a comment on one line -->",
        "text\n2. ```",
        "> " * 40 + "deeply quoted",
    ],
    ids=["comment_in_a_quote", "one_line_comment", "not_a_list", "very_deep_quote"],
)
def test_what_comes_before_does_not_hide_a_fence(before: str) -> None:
    fenced = "```\none\n\ntwo\n```"

    assert holds_whole(f"{before}\n{fenced}", fenced)


def test_a_list_item_with_nothing_in_it_ends_at_a_blank_line() -> None:
    fenced = "  ```\none\n\ntwo\n  ```"

    assert holds_whole(f"-\n\n{fenced}", fenced)


def test_an_indented_quoted_fence_closes_at_its_own_quote_depth() -> None:
    fenced = "    > ```\n    > one\n    ```\n\n    > two\n    > ```"

    assert holds_whole(f"!!! note\n\n{fenced}", fenced)


def test_a_list_that_interrupts_a_paragraph_holds_its_fence() -> None:
    fenced = "- ```\n  one\n\n  two\n  ```"

    assert holds_whole(f"text\n{fenced}", fenced)


@pytest.mark.parametrize(
    ("heading", "title"),
    [("# C#", "C#"), ("# C# ##", "C#"), ("# a\t###", "a"), ("# ###", "")],
    ids=["hash_in_a_word", "closing_run", "after_a_tab", "only_hashes"],
)
def test_only_a_closing_run_of_hashes_is_dropped(heading: str, title: str) -> None:
    assert chunk(f"{heading}\nx") == [f"{title}\n\nx" if title else "x"]


def test_a_heading_with_a_long_run_of_spaces_is_read_quickly() -> None:
    started = time.perf_counter()

    chunk("# a" + " " * 40_000 + "b\nx")

    assert time.perf_counter() - started < 1


def test_a_very_long_title_is_cut_in_the_heading_path() -> None:
    text = "# " + "a" * 10_000 + "\n## " + "b" * 10_000 + "\nx"

    assert chunk(text) == [f"{'a' * 100} > {'b' * 100}\n\nx"]

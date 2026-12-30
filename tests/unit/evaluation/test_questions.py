import corpus
import pytest
from questions import QUESTIONS, Question, hit, load, reciprocal_rank


def test_the_set_holds_45_answerable_questions_and_5_that_are_not() -> None:
    questions = load(QUESTIONS)
    assert [q.id for q in questions] == list(range(1, 51))
    assert [q.id for q in questions if not q.answerable] == [28, 29, 30, 31, 32]


def test_the_harder_questions_are_as_many_as_expected_of_each_kind() -> None:
    questions = load(QUESTIONS)
    assert {q.kind for q in questions[:32]} == {"detail"}
    kinds = ["basic", "Spanish", "misspelt", "two pages"]
    assert [q.kind for q in questions[32:44]] == [k for k in kinds for _ in range(3)]
    assert [q.kind for q in questions[44:]] == ["misspelt"] * 3 + ["two pages"] * 3
    assert [bool(q.also) for q in questions] == [
        q.kind == "two pages" for q in questions
    ]


def test_a_question_that_needs_two_pages_is_a_hit_only_with_both() -> None:
    question = Question(1, "q", True, ("a",), "x", also=("b", "c"))
    assert not hit(question, ["a"])
    assert not hit(question, ["c", "x"])
    assert hit(question, ["c", "x", "a"])
    assert reciprocal_rank(question, ["x", "c"]) == 0.5


def test_every_page_an_answer_rests_on_is_in_the_corpus() -> None:
    pages = {page.url for page in corpus.load(corpus.MANIFEST).pages}
    for question in load(QUESTIONS):
        if question.answerable:
            assert question.sources
            assert {*question.sources, *question.also} <= pages


def _question(*sources: str) -> Question:
    return Question(1, "q", True, sources, "a")


@pytest.mark.parametrize(
    ("retrieved", "rank"),
    [
        (["a"], 1.0),
        (["x", "a"], 0.5),
        # A second passage of a page already listed does not push others down.
        (["x", "x", "b"], 0.5),
        (["x", None], 0.0),
        ([], 0.0),
    ],
)
def test_the_first_right_page_sets_the_rank(
    retrieved: list[str | None], rank: float
) -> None:
    question = _question("a", "b")
    assert reciprocal_rank(question, retrieved) == rank
    assert hit(question, retrieved) is (rank > 0)


def test_no_answer_rests_on_a_page_left_out_for_its_licence() -> None:
    manifest = corpus.load(corpus.MANIFEST)
    loaded = {p.url for p in manifest.pages if manifest.libraries[p.library].reusable}
    for question in load(QUESTIONS):
        if question.answerable:
            assert {*question.sources, *question.also} <= loaded, question.id

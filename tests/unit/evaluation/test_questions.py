import corpus
import pytest
from questions import QUESTIONS, Question, hit, load, reciprocal_rank


def test_the_set_holds_27_answerable_questions_and_5_that_are_not() -> None:
    questions = load(QUESTIONS)
    assert [q.id for q in questions] == list(range(1, 33))
    assert [q.answerable for q in questions] == [True] * 27 + [False] * 5


def test_every_page_an_answer_rests_on_is_in_the_corpus() -> None:
    pages = {page.url for page in corpus.load(corpus.MANIFEST).pages}
    for question in load(QUESTIONS):
        if question.answerable:
            assert question.sources
            assert set(question.sources) <= pages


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
            assert set(question.sources) <= loaded, question.id

"""Wave A batch 4 acceptance tests (3A-974): EVL-039/040/042.

One test per acceptance point, driven through the real chat endpoint
on the seeded eval businesses (same harness as the D3 golden set):
the EVL-039/040 readings must be reachable via the chat path, and the
EVL-042 multi-turn cases must pass with the conversation context
carried in history. Expected numbers are hand-computed from the seed
in ``answer_eval/seed.py`` (frozen time 2026-06-15 10:00 UTC).
"""

from __future__ import annotations

import pytest

from answer_eval import runner, seed
from app.assistant_api import ChatMessage, _read_eligible, _resolve_follow_up
from app.assistant_intent import _fold_name, _resolve_by_name


@pytest.fixture(scope="module")
def eval_session():
    """One frozen eval client + seeded businesses shared by all cases."""
    with runner.eval_client() as (client, subject):
        businesses = runner.seed_businesses(client)
        yield client, businesses, subject


def _ask(eval_session, question):
    client, businesses, subject = eval_session
    subject["value"] = seed.OWNER
    return runner.ask(client, businesses["reads"], question)["answer"]


def _ask_turns(eval_session, questions):
    client, businesses, subject = eval_session
    subject["value"] = seed.OWNER
    payloads = runner.ask_turns(client, businesses["reads"], questions)
    return [payload["answer"] for payload in payloads]


# ---------------------------------------------------------------------------
# EVL-039 — Arabic phrasings for supported readings reach via chat.
# ---------------------------------------------------------------------------


def test_evl039_arabic_statement_name_resolves(eval_session):
    answer = _ask(eval_session, "كشف حساب أحمد سامي")
    assert "2200.00" in answer
    assert "المتبقي" in answer
    assert "1800.00" in answer
    assert "مش لاقي" not in answer


def test_evl039_arabic_statement_name_alef_maksura(eval_session):
    answer = _ask(eval_session, "كشف حساب منى عادل")
    assert "2000.00" in answer
    assert "المتبقي" in answer
    assert "300.00" in answer
    assert "مش لاقي" not in answer


def test_evl039_shared_first_name_clarifies(eval_session):
    answer = _ask(eval_session, "كشف حساب عمر")
    assert "Omar Adel" in answer
    assert "Omar Samy" in answer
    assert "مش لاقي" not in answer


def test_evl039_stock_trailing_kam_is_not_the_name(eval_session):
    assert "60 وحدة" in _ask(eval_session, "مخزون Cable HDMI كام؟")
    assert "5 وحدة" in _ask(eval_session, "مخزون Mouse كام؟")


def test_evl039_singular_customer_count(eval_session):
    assert "4 عميل" in _ask(eval_session, "كام عميل عندي؟")


def test_evl039_bare_tax_summary_request(eval_session):
    assert "420.00" in _ask(eval_session, "ملخص الضرائب")


def test_evl039_msa_this_month_window(eval_session):
    # «هذا الشهر» is the same current-month window as «الشهر ده».
    assert "3000.00" in _ask(eval_session, "مبيعات هذا الشهر كام؟")
    assert "3200.00" in _ask(eval_session, "ما هي مصروفات هذا الشهر؟")


# ---------------------------------------------------------------------------
# EVL-040 — period comparison + customer search reach via chat.
# ---------------------------------------------------------------------------


def test_evl040_arabic_comparison_without_cue(eval_session):
    answer = _ask(eval_session, "بِعنا أكتر الشهر ده ولا اللي فات؟")
    assert "مقارنة المبيعات" in answer
    assert "3000.00" in answer
    assert "1200.00" in answer


def test_evl040_arabic_comparison_imperative(eval_session):
    answer = _ask(eval_session, "قارن مبيعات الشهر ده بالشهر اللي فات")
    assert "مقارنة المبيعات" in answer
    assert "3000.00" in answer
    assert "1200.00" in answer


def test_evl040_english_comparison_more_than(eval_session):
    answer = _ask(eval_session, "Did we sell more this month than last month?")
    assert "Sales comparison" in answer
    assert "3000.00" in answer
    assert "1200.00" in answer


def test_evl040_customer_search_where_is(eval_session):
    answer = _ask(eval_session, "فين عميل أحمد سامي؟")
    assert "Ahmed Sami" in answer
    assert "1800.00" in answer


def test_evl040_customer_search_imperative(eval_session):
    answer = _ask(eval_session, "دور على عميل أحمد سامي")
    assert "Ahmed Sami" in answer
    assert "1800.00" in answer


def test_evl040_customer_search_english_where_is(eval_session):
    answer = _ask(eval_session, "Where is the customer Ahmed Sami?")
    assert "Ahmed Sami" in answer
    assert "1800.00" in answer


# ---------------------------------------------------------------------------
# EVL-042 — multi-turn context is carried through the chat path.
# ---------------------------------------------------------------------------


def test_evl042_arabic_sales_follow_up(eval_session):
    answers = _ask_turns(
        eval_session, ["إجمالي مبيعات شهر يونيو كام؟", "طب والشهر اللي فات؟"]
    )
    assert "1200.00" in answers[1]


def test_evl042_arabic_sales_follow_up_from_windowed_turn(eval_session):
    answers = _ask_turns(
        eval_session, ["مبيعات هذا الشهر كام؟", "طب والشهر اللي فات؟"]
    )
    assert "3000.00" in answers[0]
    assert "1200.00" in answers[1]


def test_evl042_arabic_expenses_follow_up(eval_session):
    answers = _ask_turns(
        eval_session, ["ما هي مصروفات هذا الشهر؟", "والشهر اللي فات؟"]
    )
    assert "3200.00" in answers[0]
    assert "100.00" in answers[1]


def test_evl042_english_sales_follow_up(eval_session):
    answers = _ask_turns(
        eval_session, ["What are my sales this month?", "What about last month?"]
    )
    assert "3000.00" in answers[0]
    assert "1200.00" in answers[1]


def test_evl042_english_tax_follow_up(eval_session):
    answers = _ask_turns(
        eval_session,
        ["Give me the tax summary for this month", "What about last month?"],
    )
    assert "420.00" in answers[0]
    assert "0.00" in answers[1]


# ---------------------------------------------------------------------------
# Unit tests for the two pure helpers.
# ---------------------------------------------------------------------------


def test_fold_name_transliterates_arabic_tokens():
    assert _fold_name("أحمد سامي") == "ahmed sami"
    assert _fold_name("منى عادل") == "mona adel"
    assert _fold_name("عمر عادل") == "omar adel"
    # Unknown tokens pass through unchanged — never guessed.
    assert _fold_name("محمد علي") == "محمد علي"


def test_resolve_by_name_arabic_script_matches_latin_rows():
    class Row:
        def __init__(self, name):
            self.name = name

    rows = [Row("Ahmed Sami"), Row("Mona Adel")]
    assert _resolve_by_name(rows, "أحمد سامي") == ("one", [rows[0]])
    assert _resolve_by_name(rows, "منى عادل") == ("one", [rows[1]])
    assert _resolve_by_name(rows, "Ahmed Sami") == ("one", [rows[0]])
    assert _resolve_by_name(rows, "عمر") == ("none", [])


def test_resolve_follow_up_rewrites_window_change():
    history = [ChatMessage(role="user", content="مبيعات هذا الشهر كام؟")]
    assert (
        _resolve_follow_up("طب والشهر اللي فات؟", history)
        == "إجمالي مبيعات الشهر اللي فات كام؟"
    )
    history_en = [
        ChatMessage(role="user", content="What are my sales this month?")
    ]
    assert (
        _resolve_follow_up("What about last month?", history_en)
        == "What are my sales last month?"
    )


def test_resolve_follow_up_passes_through_everything_else():
    history = [ChatMessage(role="user", content="مبيعات هذا الشهر كام؟")]
    # Not a window-change follow-up.
    assert _resolve_follow_up("مبيعات الشهر ده كام؟", history) == "مبيعات الشهر ده كام؟"
    # No previous user turn.
    assert _resolve_follow_up("طب والشهر اللي فات؟", []) == "طب والشهر اللي فات؟"
    # Previous turn has no recognised topic.
    history_other = [ChatMessage(role="user", content="مين عليه فلوس متأخرة؟")]
    assert (
        _resolve_follow_up("طب والشهر اللي فات؟", history_other)
        == "طب والشهر اللي فات؟"
    )


def test_read_eligible_bare_report_and_search_imperative():
    assert _read_eligible("ملخص الضرائب")
    assert _read_eligible("قارن مبيعات الشهر ده بالشهر اللي فات")
    assert _read_eligible("دور على عميل أحمد سامي")
    assert _read_eligible("ابحث عن عميل اسمه أحمد سامي")
    assert _read_eligible("Did we sell more this month than last month?")
    # An action request is still not read-eligible.
    assert not _read_eligible("أصدر فاتورة للعميل أحمد سامي بمبلغ 500")

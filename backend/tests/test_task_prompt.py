from datetime import date

import pytest
from app.services.task_prompt import build_prompt, personal_priority, resolve_date

SUNDAY = date(2026, 12, 27)


@pytest.mark.parametrize(
    ("words", "expected"),
    [
        ("today", "2026-12-27"),
        ("tomorrow morning", "2026-12-28"),
        ("amanhã", "2026-12-28"),
        ("on tuesday", "2026-12-29"),
        ("next Friday", "2027-01-01"),
        ("no sábado", "2027-01-02"),
        ("terça", "2026-12-29"),
        ("domingo", "2027-01-03"),
        ("até dia 5", "2027-01-05"),
        ("on the 27th", "2027-01-27"),
        ("in three days", "2026-12-30"),
        ("daqui a três dias", "2026-12-30"),
        ("in 2 weeks", "2027-01-10"),
        ("semana que vem na quinta-feira", "2026-12-31"),
        ("tuesday next week", "2026-12-29"),
        # Left to the model.
        ("depois de amanhã", None),
        ("dia 5 de março", None),
        ("january 12 at 9:30", None),
        ("friday the 5th", None),
        ("next week", None),
        ("15/03", None),
        ("someday", None),
        (None, None),
    ],
)
def test_simple_date_words_are_resolved_by_the_app(words, expected) -> None:
    found = resolve_date(words, SUNDAY)
    assert (str(found) if found else None) == expected


@pytest.mark.parametrize(
    ("history", "expected"),
    [
        ([], [1, 2, 3, 4, 5]),
        ([10, 20, 30], [1, 2, 3, 4, 5]),
        ([1] * 18 + [2, 3, 4], [1, 2, 3, 4, 5]),
        ([5] * 10, [5, 6, 7, 8, 9]),
        ([10] * 10 + [20] * 5 + [50] * 5, [10, 20, 50, 51, 52]),
        (list(range(10, 210, 10)), [100, 140, 170, 190, 200]),
    ],
)
def test_priority_follows_the_scale_each_user_uses(history, expected) -> None:
    assert [personal_priority(urgency, history) for urgency in range(1, 6)] == expected


def test_next_week_is_the_following_calendar_week() -> None:
    wednesday = date(2026, 12, 30)
    assert resolve_date("next week on thursday", wednesday) == date(2027, 1, 7)
    assert resolve_date("thursday", wednesday) == date(2026, 12, 31)


def test_prompt_lists_tags_tasks_and_each_weekday_once() -> None:
    context = {
        "today": "2026-12-27",
        "existing_tags": ["Home", "Repairs"],
        "tag_parents": {"Repairs": ["Home"]},
        "existing_tasks": [{"id": 4, "title": "Paint\nNote: the house"}],
    }
    prompt = build_prompt(context, 'Fix the "tap"')
    assert "- Repairs (child of Home)" in prompt
    assert "- 4: Paint Note: the house" in prompt
    assert (
        prompt.count("next Friday") == 1
        and "Friday, next Friday / sexta-feira: 2027-01-01" in prompt
    )
    assert prompt.endswith('Note:\n"Fix the \\"tap\\""')

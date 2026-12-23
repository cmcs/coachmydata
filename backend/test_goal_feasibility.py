"""
Tests for goal_feasibility.py — the LLM-backed assessment of whether a
proposed race goal (distance + date + target time) is realistic.

Per docs/design/goal-feasibility.md, this reuses the plan_generator.py
pattern (LLM discovers data via MCP tools, then returns JSON), so these
tests follow the same FakeLLM approach as
test_workout_feedback_generator.py::TestRecoveryLapRegression — capture the
prompt actually sent, and assert on its content and on JSON-response
parsing, without a real LLM or real Garmin data.
"""
from datetime import datetime, timedelta, timezone

import pytest

from goal_feasibility import assess_goal_feasibility, FEASIBILITY_TOOLS


class _FakeUser:
    def __init__(self, id='u1', email='u1@example.com'):
        self.id = id
        self.email = email


class _FakeLLM:
    """Returns a fixed response and records the call it was made with —
    never actually invokes the tool_handler, so MCPHandler/GarminRouter
    never touch a real garmin.db (safe with an empty tmp_path)."""

    def __init__(self, response_text):
        self.response_text = response_text
        self.calls = []

    def converse_with_tool_handler(self, **kwargs):
        self.calls.append(kwargs)
        return {'content': [{'text': self.response_text}]}


VALID_RESPONSE = '''```json
{
    "verdict": "achievable",
    "narrative": "Solid, consistent effort will get you there.",
    "suggested_target_seconds": null
}
```'''


def _assess(monkeypatch, tmp_path, response_text, target_time_seconds=1200, race_distance='10k', weeks_away=10):
    llm = _FakeLLM(response_text)
    monkeypatch.setattr('goal_feasibility.get_llm_client', lambda: llm)
    monkeypatch.setenv('DATA_DIR', str(tmp_path))

    user = _FakeUser()
    race_date = datetime.now() + timedelta(weeks=weeks_away)

    result = assess_goal_feasibility(user, object(), race_distance, race_date, target_time_seconds)
    return result, llm


class TestRequiresTargetTime:
    def test_raises_without_target_time_seconds(self, tmp_path):
        user = _FakeUser()
        race_date = datetime.now() + timedelta(weeks=10)

        with pytest.raises(ValueError, match='target_time_seconds'):
            assess_goal_feasibility(user, object(), '10k', race_date, None)

    def test_raises_on_zero_target_time(self, tmp_path):
        user = _FakeUser()
        race_date = datetime.now() + timedelta(weeks=10)

        with pytest.raises(ValueError, match='target_time_seconds'):
            assess_goal_feasibility(user, object(), '10k', race_date, 0)


class TestTimezoneAwareRaceDate:
    """Regression: the frontend sends race_date as an ISO string with a 'Z'
    suffix, which app.py's assess_goal_feasibility_endpoint used to parse
    straight into a timezone-aware datetime before this ran (no Goal row —
    and thus no SQLite round-trip stripping tzinfo — exists yet at this
    point). Subtracting that from datetime.now() (naive) raised
    TypeError: can't subtract offset-naive and offset-aware datetimes in
    production. app.py now normalizes to naive before calling in, but this
    function should not crash even if a future caller forgets to."""

    def test_accepts_timezone_aware_race_date(self, monkeypatch, tmp_path):
        llm = _FakeLLM(VALID_RESPONSE)
        monkeypatch.setattr('goal_feasibility.get_llm_client', lambda: llm)
        monkeypatch.setenv('DATA_DIR', str(tmp_path))

        race_date = datetime.now(timezone.utc) + timedelta(weeks=10)
        result = assess_goal_feasibility(_FakeUser(), object(), '10k', race_date, 1200)

        assert result['verdict'] == 'achievable'

    def test_accepts_naive_race_date(self, monkeypatch, tmp_path):
        llm = _FakeLLM(VALID_RESPONSE)
        monkeypatch.setattr('goal_feasibility.get_llm_client', lambda: llm)
        monkeypatch.setenv('DATA_DIR', str(tmp_path))

        race_date = datetime.now() + timedelta(weeks=10)
        result = assess_goal_feasibility(_FakeUser(), object(), '10k', race_date, 1200)

        assert result['verdict'] == 'achievable'


class TestPromptContent:
    """Regression coverage for the review decisions baked into the prompt —
    if any of these silently regress, the LLM stops seeing the guidance
    that shaped the intent doc."""

    def test_includes_goal_details(self, monkeypatch, tmp_path):
        _, llm = _assess(monkeypatch, tmp_path, VALID_RESPONSE, target_time_seconds=1230, race_distance='half', weeks_away=16)
        system_prompt = llm.calls[0]['system_prompt']

        assert 'Half Marathon' in system_prompt
        assert '20:30' in system_prompt  # 1230s formatted

    def test_uses_at_least_a_12_week_lookback(self, monkeypatch, tmp_path):
        _, llm = _assess(monkeypatch, tmp_path, VALID_RESPONSE)
        system_prompt = llm.calls[0]['system_prompt']

        # Decisions §3: recent weeks alone are unrepresentative; look back further.
        assert 'num_weeks=13' in system_prompt
        assert '12-week' in system_prompt

    def test_scopes_single_cycle_improvement_not_a_rigid_cap(self, monkeypatch, tmp_path):
        _, llm = _assess(monkeypatch, tmp_path, VALID_RESPONSE)
        system_prompt = llm.calls[0]['system_prompt']

        assert '2-5%' in system_prompt
        assert 'SINGLE training cycle' in system_prompt
        assert 'not a hard ceiling' in system_prompt

    def test_requires_a_concrete_number_not_a_bare_label(self, monkeypatch, tmp_path):
        _, llm = _assess(monkeypatch, tmp_path, VALID_RESPONSE)
        system_prompt = llm.calls[0]['system_prompt']

        assert 'never return a bare label' in system_prompt
        assert 'suggested_target_seconds' in system_prompt

    def test_only_requests_the_four_scoped_tools(self, monkeypatch, tmp_path):
        _, llm = _assess(monkeypatch, tmp_path, VALID_RESPONSE)
        tool_names = {t['toolSpec']['name'] for t in llm.calls[0]['tools']}

        assert tool_names == {'athlete_profile', 'garmin_race_predictions', 'garmin_records', 'garmin_week_summary'}


class TestToolScope:
    def test_feasibility_tools_module_constant_matches_intent(self):
        names = {t['toolSpec']['name'] for t in FEASIBILITY_TOOLS}
        assert names == {'athlete_profile', 'garmin_race_predictions', 'garmin_records', 'garmin_week_summary'}


class TestResponseParsing:
    def test_parses_valid_json_response(self, monkeypatch, tmp_path):
        result, _ = _assess(monkeypatch, tmp_path, VALID_RESPONSE)

        assert result == {
            'verdict': 'achievable',
            'narrative': 'Solid, consistent effort will get you there.',
            'suggested_target_seconds': None,
        }

    def test_parses_response_without_code_fence(self, monkeypatch, tmp_path):
        raw = '{"verdict": "conservative", "narrative": "You have more in the tank.", "suggested_target_seconds": 1140}'
        result, _ = _assess(monkeypatch, tmp_path, raw)

        assert result['verdict'] == 'conservative'
        assert result['suggested_target_seconds'] == 1140

    def test_rejects_invalid_verdict_value(self, monkeypatch, tmp_path):
        raw = '{"verdict": "maybe", "narrative": "Unclear.", "suggested_target_seconds": null}'

        with pytest.raises(ValueError, match='verdict'):
            _assess(monkeypatch, tmp_path, raw)

    def test_raises_on_unparseable_response(self, monkeypatch, tmp_path):
        with pytest.raises(ValueError, match='Failed to parse'):
            _assess(monkeypatch, tmp_path, 'not json at all')


if __name__ == '__main__':
    pytest.main([__file__, '-v'])

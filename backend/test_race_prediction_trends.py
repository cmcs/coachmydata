"""Trend markers on the dashboard's Est: times (garmin_router.get_race_predictions)."""
import sqlite3
import types

EMAIL = 'trend@example.com'


def _router(tmp_path, monkeypatch, rows):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    from paths import garmin_db_for
    path = garmin_db_for(EMAIL)
    path.parent.mkdir(parents=True)
    conn = sqlite3.connect(str(path))
    conn.execute("""CREATE TABLE race_predictions (
        calendar_date TEXT, time_5k REAL, time_10k REAL,
        time_half_marathon REAL, time_marathon REAL)""")
    conn.executemany("INSERT INTO race_predictions VALUES (?,?,?,?,?)", rows)
    conn.commit()
    conn.close()
    from garmin_router import GarminRouter
    return GarminRouter(types.SimpleNamespace(id='u1', email=EMAIL), None)


def test_compares_with_the_prediction_28_days_earlier(tmp_path, monkeypatch):
    router = _router(tmp_path, monkeypatch, [
        ('2026-10-01', 1450, 3000, 6800, 15000),   # older: ignored
        ('2026-11-03', 1400, 2900, 6700, 15000),   # exactly 28 days before
        ('2026-11-20', 1300, 2800, 6600, 14000),   # within the 28 days: ignored
        ('2026-12-01', 1380, 2930, 6720, 15500),
    ])
    trends = router.get_race_predictions()['trends']
    marker = {k: trends['5k'][k] for k in ('delta_s', 'pct', 'direction', 'since')}
    assert marker == {'delta_s': -20, 'pct': -1.4, 'direction': 'faster', 'since': '2026-11-03'}
    assert trends['10k']['direction'] == 'slower' and trends['10k']['delta_s'] == 30
    # +20 s on a half is 0.3%: flat
    assert trends['half']['direction'] == 'flat' and trends['half']['delta_s'] == 20
    assert trends['marathon']['direction'] == 'slower'


def test_uses_the_newest_row_before_a_gap(tmp_path, monkeypatch):
    router = _router(tmp_path, monkeypatch, [
        ('2026-10-20', 1400, 2900, 6700, 15000),
        ('2026-12-01', 1400, 2900, 6700, 15000),
    ])
    assert router.get_race_predictions()['trends']['5k']['since'] == '2026-10-20'


def test_no_trend_without_history_or_a_time(tmp_path, monkeypatch):
    router = _router(tmp_path, monkeypatch, [
        ('2026-11-20', 1400, None, 6700, 15000),
        ('2026-12-01', 1380, 2900, 6700, None),
    ])
    assert router.get_race_predictions()['trends'] == {}

    router = _router(tmp_path / 'b', monkeypatch, [
        ('2026-11-01', 1400, None, 6700, 15000),
        ('2026-12-01', 1380, 2900, 6700, None),
    ])
    assert set(router.get_race_predictions()['trends']) == {'5k', 'half'}


def test_popover_has_3_and_6_month_changes_and_6_months_of_history(tmp_path, monkeypatch):
    router = _router(tmp_path, monkeypatch, [
        ('2026-05-01', 1500, 3100, 7000, 16000),   # before 6 months: not in history
        ('2026-06-01', 1450, 3000, 6900, 15500),   # 6 months before
        ('2026-09-01', 1350, 2850, 6650, 14800),   # 3 months before
        ('2026-11-03', 1400, 2900, 6700, 15000),   # 28 days before
        ('2026-12-01', 1380, None, 6720, 15500),
    ])
    trends = router.get_race_predictions()['trends']
    changes = trends['5k']['changes']
    assert [(c['label'], c['delta_s'], c['direction'], c['since']) for c in changes] == [
        ('28 days', -20, 'faster', '2026-11-03'),
        ('3 months', 30, 'slower', '2026-09-01'),
        ('6 months', -70, 'faster', '2026-06-01'),
    ]
    assert trends['5k']['history'] == [
        ['2026-06-01', 1450], ['2026-09-01', 1350], ['2026-11-03', 1400], ['2026-12-01', 1380]]
    assert '10k' not in trends   # no current 10k time


def test_a_period_without_history_is_left_out(tmp_path, monkeypatch):
    router = _router(tmp_path, monkeypatch, [
        ('2026-10-15', 1400, 2900, 6700, 15000),
        ('2026-12-01', 1380, 2900, 6700, 15000),
    ])
    changes = router.get_race_predictions()['trends']['5k']['changes']
    assert [c['label'] for c in changes] == ['28 days']

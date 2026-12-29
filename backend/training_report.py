"""
Generate a formatted training report from the Garmin SQLite DB.
No LLM calls — pure data extraction for clipboard-to-Gemini workflow.
"""
import sqlite3
import traceback
from datetime import date
from pathlib import Path


def _fmt_pace_decimal(decimal_min_per_km):
    """Convert decimal min/km (e.g. 5.42) to M:SS/km string."""
    if not decimal_min_per_km:
        return "n/a"
    mins = int(decimal_min_per_km)
    secs = round((decimal_min_per_km - mins) * 60)
    if secs == 60:
        mins += 1
        secs = 0
    return f"{mins}:{secs:02d}/km"


def _q(conn, sql, params=()):
    """Run a query and return stripped text rows, skipping empty ones."""
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        rows = cur.fetchall()
        return [str(r[0]).strip() for r in rows if r[0] is not None and str(r[0]).strip()]
    except Exception:
        traceback.print_exc()
        return ['(query error: see the server log)']


def generate_report(garmin_db_path: str) -> str:
    lines = []

    def h(title):
        lines.append("=" * 50)
        lines.append(title)
        lines.append("-" * 50)

    def section(title):
        lines.append("")
        lines.append(f"{'=' * 50}")
        lines.append(title)
        lines.append("-" * 50)

    lines.append("=" * 50)
    lines.append(f"TRAINING REPORT - {date.today().strftime('%B %d, %Y')}")
    lines.append("=" * 50)

    conn = sqlite3.connect(garmin_db_path)
    try:
        # ── Latest Run ────────────────────────────────────────────────
        section("🏃 LATEST RUN")
        rows = _q(conn, """
            SELECT
                '📅 Date: ' || DATE(start_time_local) || ' at ' || TIME(start_time_local) || char(10) ||
                '📏 Distance: ' || ROUND(distance_meters/1000.0, 2) || ' km' || char(10) ||
                '⏱️  Time: ' || TIME(duration_seconds, 'unixepoch') || char(10) ||
                '⚡ Pace: ' ||
                    CAST((duration_seconds / 60) / (distance_meters/1000.0) AS INTEGER) || ':' ||
                    substr('0' || CAST(ROUND(((duration_seconds/60.0) / (distance_meters/1000.0)
                        - CAST((duration_seconds/60) / (distance_meters/1000.0) AS INTEGER)) * 60) AS INTEGER), -2)
                    || '/km' || char(10) ||
                '❤️  Heart Rate: Avg ' || COALESCE(CAST(ROUND(average_hr) AS INTEGER), 0) ||
                    ' / Max ' || COALESCE(max_hr, 0) || ' bpm' || char(10) ||
                '👟 Cadence: ' || COALESCE(CAST(ROUND(avg_cadence) AS INTEGER), 0) || ' spm' || char(10) ||
                '🔥 Power: ' || COALESCE(CAST(ROUND(avg_power) AS INTEGER), 0) || 'W' || char(10) ||
                '🏷️  Activity: ' || COALESCE(activity_name, 'Run')
            FROM activity
            WHERE activity_type = 'running'
            ORDER BY start_time_local DESC
            LIMIT 1
        """)
        lines.extend(rows)

        # ── Lap Breakdown ─────────────────────────────────────────────
        section("📊 LAP BREAKDOWN (Latest Run)")
        rows = _q(conn, """
            SELECT
                '🏃 Lap ' || split_number || ': ' ||
                ROUND(distance_meters/1000.0, 2) || 'km in ' ||
                TIME(duration_seconds, 'unixepoch') || ' (' ||
                CAST((duration_seconds/60) / (distance_meters/1000.0) AS INTEGER) || ':' ||
                substr('0' || CAST(ROUND((((duration_seconds/60.0)/(distance_meters/1000.0))
                    - CAST((duration_seconds/60)/(distance_meters/1000.0) AS INTEGER)) * 60) AS INTEGER), -2)
                || '/km)' || char(10) ||
                '   ❤️  HR: ' || COALESCE(CAST(ROUND(average_hr) AS INTEGER), 0) ||
                    ' avg / ' || COALESCE(max_hr, 0) || ' max bpm' ||
                CASE WHEN avg_cadence IS NOT NULL
                    THEN char(10) || '   👟 Cadence: ' || CAST(ROUND(avg_cadence) AS INTEGER) || ' spm'
                    ELSE '' END ||
                CASE WHEN normalized_power IS NOT NULL
                    THEN char(10) || '   ⚡ Power: ' || CAST(ROUND(normalized_power) AS INTEGER) || 'W'
                    ELSE '' END ||
                CASE WHEN json_extract(raw_json, '$.groundContactTime') IS NOT NULL
                    THEN char(10) || '   ⏱️  GCT: ' ||
                        CAST(ROUND(json_extract(raw_json, '$.groundContactTime')) AS INTEGER) || 'ms'
                    ELSE '' END ||
                CASE WHEN avg_respiration_rate IS NOT NULL
                    THEN char(10) || '   🫁 Respiration: ' ||
                        CAST(ROUND(avg_respiration_rate) AS INTEGER) || ' br/min'
                    ELSE '' END
            FROM activity_splits
            WHERE activity_id = (
                SELECT activity_id FROM activity
                WHERE activity_type = 'running'
                ORDER BY start_time_local DESC LIMIT 1
            )
            ORDER BY split_number
        """)
        lines.extend(rows)

        # ── Running Dynamics ──────────────────────────────────────────
        section("🏃 RUNNING DYNAMICS (Activity Average)")
        rows = _q(conn, """
            SELECT
                CASE WHEN avg_gct IS NOT NULL
                    THEN '⏱️  Ground Contact Time: ' || CAST(ROUND(avg_gct) AS INTEGER) || 'ms' || char(10)
                    ELSE '' END ||
                CASE WHEN json_extract(raw_json, '$.summaryDTO.groundContactBalanceLeft') IS NOT NULL
                    THEN '⚖️  L/R GCT Balance: ' ||
                        CAST(ROUND(CAST(json_extract(raw_json, '$.summaryDTO.groundContactBalanceLeft') AS REAL), 1) AS TEXT) ||
                        '% L / ' ||
                        CAST(ROUND(100 - CAST(json_extract(raw_json, '$.summaryDTO.groundContactBalanceLeft') AS REAL), 1) AS TEXT) ||
                        '% R' || char(10)
                    ELSE '' END ||
                CASE WHEN avg_vert_osc IS NOT NULL
                    THEN '↕️  Vertical Oscillation: ' || CAST(ROUND(avg_vert_osc * 10) AS INTEGER) || 'mm' || char(10)
                    ELSE '' END ||
                CASE WHEN avg_vert_ratio IS NOT NULL
                    THEN '📊 Vertical Ratio: ' || CAST(ROUND(avg_vert_ratio, 1) AS TEXT) || '%' || char(10)
                    ELSE '' END ||
                CASE WHEN avg_stride_len IS NOT NULL
                    THEN '👣 Stride Length: ' || CAST(ROUND(avg_stride_len) AS INTEGER) || 'cm'
                    ELSE '' END
            FROM running_dynamics
            WHERE activity_id = (
                SELECT activity_id FROM activity
                WHERE activity_type = 'running'
                ORDER BY start_time_local DESC LIMIT 1
            )
        """)
        if rows:
            lines.extend(rows)
        else:
            lines.append("(No advanced running dynamics available for this run)")

        # ── This Week ─────────────────────────────────────────────────
        section("📅 THIS WEEK (Mon-Today)")
        rows = _q(conn, """
            SELECT
                '🏃 Runs: ' || COUNT(*) || char(10) ||
                '📏 Total Distance: ' || ROUND(SUM(distance_meters)/1000.0, 1) || ' km' || char(10) ||
                '⏱️  Total Time: ' || TIME(SUM(duration_seconds), 'unixepoch') || char(10) ||
                '⚡ Avg Pace: ' ||
                    CAST(AVG((duration_seconds/60.0) / (distance_meters/1000.0)) AS INTEGER) || ':' ||
                    substr('0' || CAST(ROUND((AVG((duration_seconds/60.0)/(distance_meters/1000.0))
                        - CAST(AVG((duration_seconds/60.0)/(distance_meters/1000.0)) AS INTEGER)) * 60) AS INTEGER), -2)
                    || '/km' || char(10) ||
                '❤️  Avg Heart Rate: ' || CAST(ROUND(AVG(average_hr)) AS INTEGER) || ' bpm'
            FROM activity
            WHERE activity_type = 'running'
              AND DATE(start_time_local) >= DATE('now', 'weekday 0', '-6 days')
        """)
        lines.extend(rows)

        # ── Last 7 days ───────────────────────────────────────────────
        section("📊 LAST 7 DAYS")
        rows = _q(conn, """
            SELECT
                DATE(start_time_local) || ': ' ||
                ROUND(distance_meters/1000.0, 1) || 'km @ ' ||
                CAST((duration_seconds/60) / (distance_meters/1000.0) AS INTEGER) || ':' ||
                substr('0' || CAST(ROUND((((duration_seconds/60.0)/(distance_meters/1000.0))
                    - CAST((duration_seconds/60)/(distance_meters/1000.0) AS INTEGER)) * 60) AS INTEGER), -2)
                || '/km (HR ' || COALESCE(CAST(ROUND(average_hr) AS INTEGER), 0) || ') - ' ||
                COALESCE(activity_name, 'Run')
            FROM activity
            WHERE activity_type = 'running'
              AND DATE(start_time_local) >= DATE('now', '-7 days')
            ORDER BY start_time_local DESC
        """)
        lines.extend(rows if rows else ["(No runs in last 7 days)"])

        # ── HRV ───────────────────────────────────────────────────────
        section("💓 HRV TREND (Last 7 Days)")
        rows = _q(conn, """
            SELECT
                calendar_date || ': ' ||
                'Weekly Avg ' || weekly_avg || 'ms, ' ||
                'Last Night ' || last_night_avg || 'ms - ' || status
            FROM hrv
            WHERE calendar_date >= DATE('now', '-7 days')
            ORDER BY calendar_date DESC
        """)
        lines.extend(rows if rows else ["(No HRV data)"])

        # ── Race Predictions ──────────────────────────────────────────
        section("🎯 FITNESS INDICATORS")
        rows = _q(conn, """
            SELECT
                '🏁 Race Predictions (Latest):' || char(10) ||
                '   5K:       ' || TIME(time_5k, 'unixepoch') || char(10) ||
                '   10K:      ' || TIME(time_10k, 'unixepoch') || char(10) ||
                '   Half:     ' || TIME(time_half_marathon, 'unixepoch') || char(10) ||
                '   Marathon: ' || TIME(time_marathon, 'unixepoch')
            FROM race_predictions
            ORDER BY calendar_date DESC LIMIT 1
        """)
        lines.extend(rows if rows else ["(No race predictions available)"])

        # ── Personal Records ──────────────────────────────────────────
        section("🏆 PERSONAL RECORDS")
        rows = _q(conn, """
            SELECT
                CASE pr_type
                    WHEN '1' THEN '1K:       ' || TIME(value, 'unixepoch') || ' (' || pr_date || ')'
                    WHEN '2' THEN '1 Mile:   ' || TIME(value, 'unixepoch') || ' (' || pr_date || ')'
                    WHEN '3' THEN '5K:       ' || TIME(value, 'unixepoch') || ' (' || pr_date || ')'
                    WHEN '4' THEN '10K:      ' || TIME(value, 'unixepoch') || ' (' || pr_date || ')'
                    WHEN '5' THEN 'Half:     ' || TIME(value, 'unixepoch') || ' (' || pr_date || ')'
                    WHEN '6' THEN 'Marathon: ' || TIME(value, 'unixepoch') || ' (' || pr_date || ')'
                END
            FROM personal_record
            WHERE pr_type IN ('1','2','3','4','5','6')
              AND activity_type = 'running'
            ORDER BY CAST(pr_type AS INTEGER)
        """)
        lines.extend(rows if rows else ["(No personal records)"])

    finally:
        conn.close()

    lines.append("")
    lines.append("=" * 50)
    lines.append("END OF REPORT")
    lines.append("=" * 50)

    return "\n".join(lines)

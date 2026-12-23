"""
Monthly AI cost summary: what each user and feature cost, what failed, and
what the money produced (plans kept, optional sessions done, food entries
logged, feedback notes written), to judge whether each feature is worth it.

`summary()` backs GET /api/ai-usage (Settings → AI usage); run this file for
the same as text:

    python ai_usage_report.py              # this month
    python ai_usage_report.py 2026-11      # a given month

In prod: docker exec -u app -w /app/backend coachmydata-app-1 python ai_usage_report.py

Costs are estimates from anthropic_client.PRICES; the Anthropic Console is the
bill. Before ai_usage existed (22 Nov 2026) only chat replies were costed
(backfilled from saved messages), so earlier months under-count.
"""
import sys
from datetime import date

from sqlalchemy import text

# Before this, only chat was recorded
LOGGING_STARTED = '2026-11-22'

FEATURE_LABELS = {
    'chat': 'Coach chat',
    'plan': 'Plan builds',
    'goal_check': 'Goal checks',
    'optional_session': 'Optional sessions',
    'food': 'Food estimates',
    'workout_feedback': 'Workout feedback',
    'activity_report': 'Activity reports',
    'exercise_guide': 'Exercise how-tos',
    'untagged': 'Other',
}


# Family name for each model ID prefix: versions of one family add up together
MODEL_FAMILIES = (
    ('claude-fable', 'Fable'), ('claude-mythos', 'Mythos'), ('claude-opus', 'Opus'),
    ('claude-sonnet', 'Sonnet'), ('claude-haiku', 'Haiku'), ('gemini', 'Gemini'),
    ('amazon.nova', 'Nova'),
)


def model_family(model):
    """'claude-opus-5-5' -> 'Opus'; Bedrock's 'eu.anthropic.claude-haiku-...' too"""
    m = (model or '').lower()
    for prefix, name in MODEL_FAMILIES:
        if prefix in m:
            return name
    return model or 'Unknown'


def month_bounds(month):
    y, m = map(int, month.split('-'))
    start = date(y, m, 1)
    end = date(y + (m == 12), m % 12 + 1, 1)
    return start.isoformat(), end.isoformat()


def summary(db, month, user_ids=None):
    """The month's usage for user_ids (None = everyone), as plain data"""
    start, end = month_bounds(month)

    def q(sql, **kw):
        return db.execute(text(sql), {'start': start, 'end': end, **kw}).fetchall()

    users = q('SELECT id, name, email FROM users ORDER BY created_at')
    if user_ids is not None:
        users = [u for u in users if u[0] in user_ids]

    out_users = []
    for uid, name, email in users:
        features = [
            {'feature': f, 'label': FEATURE_LABELS.get(f, f), 'calls': calls,
             'cost_usd': round(cost or 0, 4), 'failed': failed, 'wasted_usd': round(wasted or 0, 4)}
            for f, calls, cost, failed, wasted in q(
                """SELECT feature, COUNT(*), SUM(cost_usd),
                          SUM(CASE WHEN outcome != 'ok' THEN 1 ELSE 0 END),
                          SUM(CASE WHEN outcome != 'ok' THEN cost_usd ELSE 0 END)
                   FROM ai_usage WHERE user_id = :u AND created_at >= :start AND created_at < :end
                   GROUP BY feature ORDER BY SUM(cost_usd) DESC""", u=uid)
        ]
        cost_of = {f['feature']: f['cost_usd'] for f in features}
        calls_of = {f['feature']: f['calls'] for f in features}

        chat_modes = [
            {'mode': mode or 'unknown', 'replies': n, 'cost_usd': round(cost or 0, 4),
             'per_reply_usd': round((cost or 0) / n, 4)}
            for mode, n, cost in q(
                """SELECT detail, COUNT(*), SUM(cost_usd) FROM ai_usage
                   WHERE user_id = :u AND feature = 'chat' AND outcome = 'ok'
                   AND created_at >= :start AND created_at < :end
                   GROUP BY detail ORDER BY SUM(cost_usd) DESC""", u=uid)
        ]

        plan_status = dict(q("""SELECT status, COUNT(*) FROM training_plans WHERE user_id = :u
                                AND created_at >= :start AND created_at < :end GROUP BY status""", u=uid))
        rebuilds = q("""SELECT COUNT(*) FROM plan_adjustments WHERE user_id = :u AND kind = 'rebuild'
                        AND created_at >= :start AND created_at < :end""", u=uid)[0][0]
        opt = dict(q("""SELECT status, COUNT(*) FROM optional_sessions WHERE user_id = :u
                        AND kind != 'none' AND created_at >= :start AND created_at < :end
                        GROUP BY status""", u=uid))
        food = q("""SELECT COUNT(*) FROM food_entries WHERE user_id = :u AND source = 'ai_estimate'
                    AND logged_at >= :start AND logged_at < :end""", u=uid)[0][0]
        notes = q("""SELECT COUNT(*) FROM ai_usage WHERE user_id = :u AND feature = 'workout_feedback'
                     AND outcome = 'ok' AND created_at >= :start AND created_at < :end""", u=uid)[0][0]

        produced = {
            'plan': {'built': sum(plan_status.values()), 'rebuilt': rebuilds,
                     'active': plan_status.get('active', 0)},
            'optional_session': {'suggested': sum(v for k, v in opt.items() if k != 'replaced'),
                                 'done': opt.get('done', 0), 'dismissed': opt.get('dismissed', 0)},
            'food': {'entries': food},
            'workout_feedback': {'notes': notes},
            'goal_check': {'checks': calls_of.get('goal_check', 0)},
            'activity_report': {'reports': calls_of.get('activity_report', 0)},
        }
        for key, out in produced.items():
            out['cost_usd'] = cost_of.get(key, 0)

        out_users.append({
            'user_id': uid, 'name': name or email,
            'cost_usd': round(sum(cost_of.values()), 4),
            'features': features, 'chat_modes': chat_modes, 'produced': produced,
        })

    ids = [u['user_id'] for u in out_users]
    failures = []
    if ids:
        names = {u['user_id']: u['name'] for u in out_users}
        marks = ','.join(f':id{i}' for i in range(len(ids)))
        failures = [
            {'at': str(ts), 'name': names.get(uid), 'feature': f,
             'label': FEATURE_LABELS.get(f, f), 'outcome': outcome,
             'cost_usd': round(cost or 0, 4), 'error': (error or '')[:200]}
            for ts, uid, f, outcome, cost, error in q(
                f"""SELECT created_at, user_id, feature, outcome, cost_usd, error FROM ai_usage
                    WHERE outcome != 'ok' AND user_id IN ({marks})
                    AND created_at >= :start AND created_at < :end
                    ORDER BY cost_usd DESC LIMIT 10""", **{f'id{i}': v for i, v in enumerate(ids)})
        ]

    # Cost per model family for the users shown, costliest first. Gemini runs
    # on the free tier (gemini_client records $0), so it's marked free.
    models = {}
    if ids:
        for model, provider, calls, cost in q(
                f"""SELECT model, provider, COUNT(*), SUM(cost_usd) FROM ai_usage
                    WHERE user_id IN ({marks}) AND created_at >= :start AND created_at < :end
                    GROUP BY model, provider""", **{f'id{i}': v for i, v in enumerate(ids)}):
            name = model_family(model)
            m = models.setdefault(name, {'model': name, 'calls': 0, 'cost_usd': 0.0, 'free': True})
            m['calls'] += calls
            m['cost_usd'] += cost or 0
            m['free'] = m['free'] and (provider == 'gemini' or name == 'Gemini')
    by_model = sorted(
        ({**m, 'cost_usd': round(m['cost_usd'], 4)} for m in models.values()),
        key=lambda m: (m['free'], -m['cost_usd'], m['model']))

    return {
        'month': month,
        # Before this date only chat was costed: other features' cost is unknown, not $0
        'logging_started': LOGGING_STARTED,
        'partial': start < LOGGING_STARTED,
        'total_usd': round(sum(u['cost_usd'] for u in out_users), 4),
        'users': out_users,
        'models': by_model,
        'failures': failures,
    }


def as_text(s):
    lines = [f"AI usage {s['month']} (estimated $; the Anthropic Console is the bill)"]
    if s['partial']:
        lines.append(f"Note: only chat was costed before {s['logging_started']}; "
                     f"other features show 'not recorded' then.")

    def money(cost):
        return 'not recorded' if (s['partial'] and not cost) else f'${cost:.2f}'

    total = s['total_usd']
    lines.append(f'\nTotal ${total:.2f}')
    if s['models']:
        lines.append('By model: ' + ', '.join(
            f"{m['model']} free ({m['calls']} calls)" if m['free'] else f"{m['model']} ${m['cost_usd']:.2f}"
            for m in s['models']))
    for u in s['users']:
        share = f" ({u['cost_usd'] / total:.0%})" if total else ''
        lines.append(f"\n{u['name']}: ${u['cost_usd']:.2f}{share}")
        for f in u['features']:
            failed = f", {f['failed']} failed (${f['wasted_usd']:.2f})" if f['failed'] else ''
            lines.append(f"  {f['label']:<20}{f['calls']:>4} calls  ${f['cost_usd']:.2f}{failed}")
        for m in u['chat_modes']:
            lines.append(f"  chat {m['mode']:<15}{m['replies']:>4} replies ${m['cost_usd']:.2f}"
                         f" (${m['per_reply_usd']:.2f} a reply)")
        p = u['produced']
        if p['plan']['built'] or p['plan']['rebuilt'] or p['plan']['cost_usd']:
            lines.append(f"  plans: {p['plan']['built']} built, {p['plan']['rebuilt']} rebuilt, "
                         f"{p['plan']['active']} active; {money(p['plan']['cost_usd'])}")
        o = p['optional_session']
        if o['suggested'] or o['cost_usd']:
            lines.append(f"  optional sessions: {o['suggested']} suggested, {o['done']} done, "
                         f"{o['dismissed']} dismissed; {money(o['cost_usd'])}")
        if p['food']['entries'] or p['food']['cost_usd']:
            lines.append(f"  food: {p['food']['entries']} AI-estimated entries; {money(p['food']['cost_usd'])}")
        if p['workout_feedback']['notes'] or p['workout_feedback']['cost_usd']:
            lines.append(f"  workout feedback: {p['workout_feedback']['notes']} notes; "
                         f"{money(p['workout_feedback']['cost_usd'])}")
    if s['failures']:
        lines.append('\nCostliest failures')
        for f in s['failures']:
            lines.append(f"  {f['at'][:16]}  {f['name']:<14}{f['label']:<20}{f['outcome']:<15}"
                         f"${f['cost_usd']:.2f}  {f['error'][:60]}")
    return '\n'.join(lines)


if __name__ == '__main__':
    from database import SessionLocal
    month = sys.argv[1] if len(sys.argv) > 1 else date.today().strftime('%Y-%m')
    db = SessionLocal()
    try:
        print(as_text(summary(db, month)))
    finally:
        db.close()

# Goal Feasibility Assessment — Intent

## Problem Statement

Today, creating a Goal (`GoalsView.jsx`) is a bare form: name, distance, race date,
optional target time, optional notes. Nothing evaluates whether the combination is
realistic. A user can set a marathon PB target 6 weeks out, or a 5K goal so
conservative it wastes months of fitness, and the app has no opinion either way —
it just saves the row.

**Request** (user's own framing): after the distance and target time are entered,
Coach Assistant should assess feasibility and give considered advice, in the voice
of an experienced running coach helping the athlete land on the *best* goal to
attempt — not just validate the one they typed. Roughly three verdict shapes:

- **Unrealistic** — too big a jump for a single training cycle, or not enough time
  before race day to prepare safely.
- **Achievable** — realistic, but flag the level of commitment/consistency it will
  actually take.
- **Conservative** — comfortably inside current fitness, leaving time/performance
  on the table.

The user explicitly said to treat their framing as guidance, not a spec — use
general coaching best practice to fill in the actual assessment logic.

## Verdict output shape

A verdict is never a bare label. Every response pairs the category with the
reasoning behind it, and — especially for a stretch or borderline goal — a
concrete alternative target with its own rationale, not just a rejection. Example
of the shape a real response should take: *"Sub-20 is too big a step for one
training cycle, but 20:30 is achievable with solid commitment and builds a
platform for further gains."* The "Achievable" and "Unrealistic" cases in
particular should usually name a number, not just a category.

## Coaching Best-Practice Considerations

These are the factors an experienced coach would actually weigh, and what
"feasibility" should be a function of:

1. **Training cycle length vs. distance.** Each race distance has a rough minimum
   prep window for a *meaningful* target push (not just finishing): 5K/10K ~6-8
   weeks, half marathon ~8-12 weeks, marathon ~12-16+ weeks — shorter if the goal
   is conservative relative to current fitness, longer if it demands a real jump.
2. **Size of the time jump vs. current fitness.** Compare the target against
   Garmin's VO2max-based race predictions (`garmin_race_predictions`) and actual
   recent PRs (`garmin_records`) for the same or an equivalent distance. A
   same-cycle improvement of roughly 2-5% off a recent comparable result is a
   normal "achievable with commitment" ask for a trained runner over a *single*
   training cycle — but that is not a rigid ceiling. For a longer-horizon goal
   (e.g. a marathon 6-12+ months out), a larger cumulative improvement can be
   realistic if it's built progressively across multiple cycles rather than
   assumed in one jump — the time-to-race should scale what "achievable" means,
   not a flat percentage. Novice runners (thin race history) can also safely
   target larger relative jumps; well-trained runners see smaller marginal gains.
3. **Current training base.** Don't lean on recent weeks alone — they can be
   unrepresentative (e.g. still recovering 4 weeks after a marathon). Look back
   at least 12 weeks (`garmin_week_summary`) to read the bigger picture of volume
   and consistency, and pull in Garmin's own fitness-trend indicators (VO2max
   trend, training load/status) rather than relying on volume alone, relative to
   what the distance and target typically demand — e.g. a marathon sub-4:00
   target from a 15km/week base is a different conversation than from
   50km/week.
4. **Athlete context.** Age, injury/recovery considerations, and stated
   preferences from `athlete_profile` — recovery capacity and realistic weekly
   commitment shift with age and life context, not just fitness numbers.
5. **Data sufficiency.** A new user with little Garmin history won't support a
   confident numeric verdict — the assessment should say so plainly rather than
   fabricate precision, and lean more on general best-practice heuristics (cycle
   length, typical jump sizes) than on this specific athlete's trend data. See
   [Decisions §5](#decisions) — this is the resolved behavior, not just a caveat.

This keeps with the project's existing design principle (`CLAUDE.md`): the
*judgment* here — what's realistic, what's a stretch, what's sandbagging — belongs
to the LLM reasoning over discovered data, not hardcoded thresholds in application
code. This doc should only fix the inputs/outputs and trigger point, not encode
the coaching logic itself.

## Proposed Shape

- New backend capability that, given `race_distance`, `race_date`, and
  `target_time_seconds`, runs an LLM pass reusing the existing MCP tools
  (`athlete_profile`, `garmin_race_predictions`, `garmin_records`,
  `garmin_week_summary` — pulled over a 12-week-plus window, not just the most
  recent few) — the same discovery pattern `plan_generator.py` already uses —
  and returns a verdict + narrative coaching assessment, per the
  [verdict output shape](#verdict-output-shape) above.
- Surfaced inline in the New Goal flow in `GoalsView.jsx` as a card once distance,
  date, and target time are all filled — with a path into the existing Coach
  Assistant chat (`ChatDrawer`) for the user to ask follow-ups in conversation
  ("what if I pushed the date back a month?").
- Voice/tone should match the house style already established for coaching
  copy (`coaching_prompt.py`, `workout_feedback_generator.py`'s recently-warmed
  system prompt): supportive but honest, specific, not a cheerleader.

## Decisions

Resolved during review. Supersedes the original open questions.

1. **Trigger surface** — Hybrid. A verdict card appears inline in the New Goal
   form once distance + date + target time are filled; the user can continue into
   Coach Assistant chat for follow-up questions rather than everything being
   confined to a static card.
2. **Blocking vs. advisory** — Advisory only. A user can save an "Unrealistic"
   goal as-is; no forced acknowledgement/override step.
3. **No target time given** — The assessment only runs once a target time is
   entered. Distance + date alone does not trigger it (`target_time_seconds`
   stays optional on the model; the assessment simply doesn't fire without one).
4. **Latency** — Blocking: the assessment runs before "Create Goal" is enabled.
   Since this is a multi-second LLM + MCP round-trip, the UI needs a
   non-deterministic progress indicator so the user has clear visibility that
   something is happening — ideally cycling through the latest status summary as
   it becomes available, similar in spirit to the `progress_message` pattern
   already used for Garmin sync (`SyncingScreen.jsx`).
5. **Thin-data users** — Falls back to general best-practice heuristics only
   (cycle length, typical jump-size ranges). No refusal, no interrogating the
   user first — just quietly less specific, without fabricating a confident
   numeric verdict from sparse data.
6. **Persistence** — Ephemeral. Shown once at creation time; not stored on the
   `Goal` row.
7. **Overlap with plan generation** — Folded into the existing plan-generation
   reasoning: `plan_generator.py` already reasons over this same athlete data to
   set paces/volumes, so no separate reusable "feasibility module" gets built
   for it to call. **Timing note worth flagging**: this doesn't collapse into a
   *single* LLM call, since plan generation is a distinct, later, explicit user
   action (the "Generate AI training plan" button on an existing goal — see
   `handleGeneratePlan` in `GoalsView.jsx`) that can happen well after the goal
   was created. Combined with #6 (ephemeral, not persisted), the goal-creation
   verdict and the plan-generation reasoning are necessarily two separate LLM
   calls at two separate times — "folded in" means no new distinct feasibility
   module/code path inside `plan_generator.py` itself, not one shared call.
8. **Editing an existing goal** — Out of scope for now. Goals stay create/delete
   only; no assessment re-run on edit since editing doesn't exist yet.

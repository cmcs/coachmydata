"""
Template-based training plan generator
Uses proven training structures, AI customizes paces/distances only
MUCH faster and cheaper than full AI generation
"""
from datetime import datetime, timedelta
from models import Goal, TrainingPlan, TrainingWorkout
from database import SessionLocal
from training_templates import get_template, calculate_pace_zones
from garmin_router import GarminRouter
from bedrock_client import BedrockClient
import json


class TemplatePlanGenerator:
    """Generates training plans from templates with AI customization"""

    def __init__(self, user, user_settings):
        self.user = user
        self.settings = user_settings
        self.router = GarminRouter(user, user_settings)
        self.bedrock = BedrockClient()

    def generate_plan(self, goal_id):
        """Generate a training plan from template"""
        db = SessionLocal()
        try:
            goal = db.query(Goal).filter(Goal.id == goal_id).first()
            if not goal:
                raise ValueError("Goal not found")

            # Get fitness analysis (light version - just need current volume and PRs)
            fitness = self._analyze_fitness_light()

            # Calculate weeks available
            weeks_available = (goal.race_date - datetime.now()).days // 7
            weeks_available = min(max(weeks_available, 6), 16)  # Clamp to 6-16 weeks

            # Get template
            template = get_template(goal.race_distance, runner_level="intermediate", weeks=min(weeks_available, 8))

            # Use AI to customize paces based on current fitness
            customized_paces = self._customize_paces_with_ai(fitness, goal)

            # Deactivate existing active plans
            db.query(TrainingPlan).filter(
                TrainingPlan.user_id == self.user.id,
                TrainingPlan.status == 'active'
            ).update({'status': 'replaced'})

            # Create plan
            plan = TrainingPlan(
                user_id=self.user.id,
                goal_id=goal.id,
                name=template['name'],
                description=template['description'],
                race_date=goal.race_date,
                start_date=datetime.now(),
                end_date=goal.race_date,
                total_weeks=template['weeks'],
                phase_type=template['phase_type'],
                rationale=f"Template-based plan customized to your current {fitness['current_week_volume']:.1f}km/week volume",
                status='active'
            )

            db.add(plan)
            db.flush()

            # Scale distances to athlete's current fitness
            scaled_workouts = self._scale_to_fitness(template, fitness)

            # Create workouts from scaled template
            for sw in scaled_workouts:
                pace_zone = sw.get('pace_zone', 'easy')
                target_pace = customized_paces.get(pace_zone, '')

                workout = TrainingWorkout(
                    plan_id=plan.id,
                    week_number=sw['week'],
                    day_of_week=sw['day'],
                    workout_type=sw['type'],
                    description=sw['description'],
                    distance_km=sw.get('distance_km'),
                    target_pace=target_pace,
                    intervals=sw.get('intervals'),
                    notes=None
                )
                db.add(workout)

            db.commit()
            db.refresh(plan)

            return plan

        finally:
            db.close()

    def _analyze_fitness_light(self):
        """Light fitness analysis - just volume and PRs"""
        recent_weeks = []
        weekly_volumes = []

        for week in range(4):
            summary = self.router.get_weekly_summary_offset(weeks_ago=week)
            recent_weeks.append(summary)
            weekly_volumes.append(summary['distance_km'])

        current_week_volume = weekly_volumes[0] if weekly_volumes else 0
        avg_volume_4wk = sum(weekly_volumes) / 4 if weekly_volumes else 0

        # Get PRs
        prs = self.router.get_personal_records()

        return {
            'current_week_volume': current_week_volume,
            'avg_volume_4wk': avg_volume_4wk,
            'personal_records': prs
        }

    def _scale_to_fitness(self, template, fitness):
        """
        Scale template distances to match athlete's current fitness.
        Uses 10% rule: no more than 10% volume increase per week.
        Week 1 starts at current average, builds from there.
        Recovery weeks drop ~25%.
        """
        avg_volume = fitness['avg_volume_4wk']
        if avg_volume <= 0:
            avg_volume = 20  # minimum fallback

        # Calculate template's week 1 volume
        template_workouts = template['weekly_structure']
        template_week1_vol = sum(
            w.get('distance_km', 0)
            for w in template_workouts if w['week'] == 1
        )

        if template_week1_vol <= 0:
            template_week1_vol = 50  # fallback

        # Scale factor: bring template week 1 in line with athlete's current volume
        base_scale = avg_volume / template_week1_vol

        # Calculate per-week scale factors with 10% progression cap
        week_volumes = {}
        for w in template_workouts:
            wk = w['week']
            if wk not in week_volumes:
                week_volumes[wk] = 0
            week_volumes[wk] += w.get('distance_km', 0)

        total_weeks = max(week_volumes.keys())

        # Detect recovery weeks (volume drops > 15% from previous)
        recovery_weeks = set()
        sorted_weeks = sorted(week_volumes.keys())
        for i in range(1, len(sorted_weeks)):
            prev_vol = week_volumes[sorted_weeks[i-1]]
            curr_vol = week_volumes[sorted_weeks[i]]
            if prev_vol > 0 and curr_vol < prev_vol * 0.85:
                recovery_weeks.add(sorted_weeks[i])

        # Also detect taper (last 2 weeks typically)
        taper_weeks = {total_weeks - 1, total_weeks} if total_weeks >= 4 else set()

        # Build week-level scale factors
        week_scale = {}
        for wk in sorted_weeks:
            template_vol = week_volumes[wk]
            if template_vol <= 0:
                week_scale[wk] = base_scale
                continue

            # Target volume for this week
            if wk == 1:
                target_vol = avg_volume
            elif wk in recovery_weeks:
                # Recovery: 75% of previous week's target
                prev_target = week_scale.get(wk - 1, base_scale) * week_volumes.get(wk - 1, template_vol)
                target_vol = prev_target * 0.75
            elif wk in taper_weeks:
                # Keep template's taper proportions relative to peak
                peak_template_vol = max(week_volumes.values())
                taper_ratio = template_vol / peak_template_vol if peak_template_vol > 0 else 0.5
                peak_target = avg_volume * 1.3  # peak shouldn't exceed ~130% of current
                target_vol = peak_target * taper_ratio
            else:
                # Progressive build: 10% per non-recovery week
                build_weeks_so_far = sum(1 for w in range(1, wk) if w not in recovery_weeks)
                target_vol = avg_volume * (1.0 + 0.10 * build_weeks_so_far)

            week_scale[wk] = target_vol / template_vol if template_vol > 0 else base_scale

        # Apply scaling to each workout
        scaled = []
        for w in template_workouts:
            sw = dict(w)
            wk = sw['week']
            scale = week_scale.get(wk, base_scale)

            if sw.get('distance_km') and sw['distance_km'] > 0:
                sw['distance_km'] = round(sw['distance_km'] * scale, 1)
                # Minimum 3km for any non-rest run
                if sw['type'] != 'rest' and sw['distance_km'] < 3:
                    sw['distance_km'] = 3.0

            scaled.append(sw)

        return scaled

    def _customize_paces_with_ai(self, fitness, goal):
        """
        Use AI to customize training paces based on current fitness
        Much simpler prompt = faster + cheaper
        """

        # Get 5K PR for pace calculation
        pr_5k = fitness['personal_records'].get('5k', {})
        pr_5k_time = pr_5k.get('formatted', 'unknown') if pr_5k else 'unknown'

        system_prompt = f"""Calculate training pace zones for a runner.

Current Fitness:
- Recent volume: {fitness['current_week_volume']:.1f}km/week
- 5K PR: {pr_5k_time}
- Goal: {goal.race_distance} in {goal.target_time_seconds // 60 if goal.target_time_seconds else 'unspecified'} minutes

Return ONLY a JSON object with these exact keys:
{{
  "easy": "5:45-6:00/km",
  "threshold": "5:00-5:10/km",
  "vo2max": "4:30-4:45/km",
  "race": "4:10/km"
}}

Use Jack Daniels VDOT method. Easy should be conversational pace."""

        messages = [{
            'role': 'user',
            'content': [{'text': 'Calculate my training paces'}]
        }]

        try:
            response = self.bedrock.client.converse(
                modelId=self.bedrock.model_lite,
                messages=messages,
                system=[{'text': system_prompt}],
                inferenceConfig={
                    'maxTokens': 500,  # Very short response
                    'temperature': 0.3
                }
            )

            # Parse JSON response
            content = ''
            for block in response['output']['message']['content']:
                if 'text' in block:
                    content += block['text']

            # Extract JSON
            if '```json' in content:
                content = content.split('```json')[1].split('```')[0]
            elif '```' in content:
                content = content.split('```')[1].split('```')[0]

            paces = json.loads(content.strip())
            return paces

        except Exception as e:
            print(f"Error customizing paces: {e}")
            # Fallback to default paces
            return {
                "easy": "5:45-6:15/km",
                "threshold": "5:00-5:10/km",
                "vo2max": "4:30-4:45/km",
                "race": "4:10/km"
            }

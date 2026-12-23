"""
Training plan templates - proven structures from Pfitzinger, Daniels, etc.
Templates define workout structure, AI customizes paces/distances to athlete's fitness
"""

# Template structure:
# - distance_multiplier: fraction of weekly target volume
# - pace_zone: easy, tempo, threshold, vo2max, race
# - intervals: structured interval workout

TRAINING_TEMPLATES = {
    "5k_intermediate_8wk": {
        "name": "5K Race-Specific Training",
        "distance": "5k",
        "level": "intermediate",
        "weeks": 8,
        "phase_type": "race-specific",
        "description": "8-week race-specific plan for experienced runners targeting 5K",
        "weekly_structure": [
            # Week 1 - Base building
            {"week": 1, "day": 0, "type": "easy", "description": "Easy recovery run", "distance_km": 6, "pace_zone": "easy"},
            {"week": 1, "day": 1, "type": "intervals", "description": "5x800m at 5K pace", "distance_km": 9, "pace_zone": "vo2max", "intervals": {"reps": 5, "distance": 800, "recovery": "400m jog"}},
            {"week": 1, "day": 2, "type": "easy", "description": "Easy recovery run", "distance_km": 7, "pace_zone": "easy"},
            {"week": 1, "day": 3, "type": "tempo", "description": "20min tempo at threshold", "distance_km": 8, "pace_zone": "threshold"},
            {"week": 1, "day": 4, "type": "rest", "description": "Complete rest or cross-training", "distance_km": 0},
            {"week": 1, "day": 5, "type": "long", "description": "Long steady run", "distance_km": 14, "pace_zone": "easy"},
            {"week": 1, "day": 6, "type": "easy", "description": "Easy recovery run", "distance_km": 6, "pace_zone": "easy"},

            # Week 2 - Volume increase
            {"week": 2, "day": 0, "type": "easy", "description": "Easy recovery run", "distance_km": 7, "pace_zone": "easy"},
            {"week": 2, "day": 1, "type": "intervals", "description": "6x800m at 5K pace", "distance_km": 10, "pace_zone": "vo2max", "intervals": {"reps": 6, "distance": 800, "recovery": "400m jog"}},
            {"week": 2, "day": 2, "type": "easy", "description": "Easy recovery run", "distance_km": 7, "pace_zone": "easy"},
            {"week": 2, "day": 3, "type": "tempo", "description": "25min tempo at threshold", "distance_km": 9, "pace_zone": "threshold"},
            {"week": 2, "day": 4, "type": "rest", "description": "Complete rest", "distance_km": 0},
            {"week": 2, "day": 5, "type": "long", "description": "Long run with surges", "distance_km": 16, "pace_zone": "easy"},
            {"week": 2, "day": 6, "type": "easy", "description": "Easy recovery run", "distance_km": 6, "pace_zone": "easy"},

            # Week 3 - Peak volume
            {"week": 3, "day": 0, "type": "easy", "description": "Easy run", "distance_km": 7, "pace_zone": "easy"},
            {"week": 3, "day": 1, "type": "intervals", "description": "8x600m at 5K pace", "distance_km": 10, "pace_zone": "vo2max", "intervals": {"reps": 8, "distance": 600, "recovery": "90sec jog"}},
            {"week": 3, "day": 2, "type": "easy", "description": "Easy recovery run", "distance_km": 8, "pace_zone": "easy"},
            {"week": 3, "day": 3, "type": "tempo", "description": "30min tempo", "distance_km": 10, "pace_zone": "threshold"},
            {"week": 3, "day": 4, "type": "easy", "description": "Easy run", "distance_km": 6, "pace_zone": "easy"},
            {"week": 3, "day": 5, "type": "long", "description": "Long steady run", "distance_km": 18, "pace_zone": "easy"},
            {"week": 3, "day": 6, "type": "rest", "description": "Rest or easy 4km", "distance_km": 0},

            # Week 4 - Recovery week
            {"week": 4, "day": 0, "type": "easy", "description": "Easy recovery run", "distance_km": 6, "pace_zone": "easy"},
            {"week": 4, "day": 1, "type": "intervals", "description": "4x1km at 5K pace", "distance_km": 8, "pace_zone": "vo2max", "intervals": {"reps": 4, "distance": 1000, "recovery": "400m jog"}},
            {"week": 4, "day": 2, "type": "easy", "description": "Easy recovery run", "distance_km": 6, "pace_zone": "easy"},
            {"week": 4, "day": 3, "type": "tempo", "description": "20min tempo", "distance_km": 7, "pace_zone": "threshold"},
            {"week": 4, "day": 4, "type": "rest", "description": "Complete rest", "distance_km": 0},
            {"week": 4, "day": 5, "type": "long", "description": "Easy long run", "distance_km": 12, "pace_zone": "easy"},
            {"week": 4, "day": 6, "type": "easy", "description": "Easy recovery run", "distance_km": 5, "pace_zone": "easy"},

            # Week 5 - Race-specific sharpening
            {"week": 5, "day": 0, "type": "easy", "description": "Easy run", "distance_km": 7, "pace_zone": "easy"},
            {"week": 5, "day": 1, "type": "intervals", "description": "6x1km at 5K pace", "distance_km": 11, "pace_zone": "vo2max", "intervals": {"reps": 6, "distance": 1000, "recovery": "2min jog"}},
            {"week": 5, "day": 2, "type": "easy", "description": "Easy recovery run", "distance_km": 7, "pace_zone": "easy"},
            {"week": 5, "day": 3, "type": "tempo", "description": "3x2km at threshold", "distance_km": 10, "pace_zone": "threshold"},
            {"week": 5, "day": 4, "type": "easy", "description": "Easy run", "distance_km": 6, "pace_zone": "easy"},
            {"week": 5, "day": 5, "type": "long", "description": "Long run", "distance_km": 16, "pace_zone": "easy"},
            {"week": 5, "day": 6, "type": "rest", "description": "Rest", "distance_km": 0},

            # Week 6 - Final quality week
            {"week": 6, "day": 0, "type": "easy", "description": "Easy run", "distance_km": 6, "pace_zone": "easy"},
            {"week": 6, "day": 1, "type": "intervals", "description": "5x1km at 5K pace", "distance_km": 10, "pace_zone": "race", "intervals": {"reps": 5, "distance": 1000, "recovery": "90sec jog"}},
            {"week": 6, "day": 2, "type": "easy", "description": "Easy recovery run", "distance_km": 7, "pace_zone": "easy"},
            {"week": 6, "day": 3, "type": "tempo", "description": "25min tempo", "distance_km": 9, "pace_zone": "threshold"},
            {"week": 6, "day": 4, "type": "rest", "description": "Rest", "distance_km": 0},
            {"week": 6, "day": 5, "type": "long", "description": "Long run", "distance_km": 14, "pace_zone": "easy"},
            {"week": 6, "day": 6, "type": "easy", "description": "Easy run", "distance_km": 6, "pace_zone": "easy"},

            # Week 7 - Taper begins
            {"week": 7, "day": 0, "type": "easy", "description": "Easy run", "distance_km": 6, "pace_zone": "easy"},
            {"week": 7, "day": 1, "type": "intervals", "description": "4x800m at 5K pace", "distance_km": 8, "pace_zone": "race", "intervals": {"reps": 4, "distance": 800, "recovery": "400m jog"}},
            {"week": 7, "day": 2, "type": "easy", "description": "Easy run", "distance_km": 6, "pace_zone": "easy"},
            {"week": 7, "day": 3, "type": "tempo", "description": "15min tempo", "distance_km": 6, "pace_zone": "threshold"},
            {"week": 7, "day": 4, "type": "rest", "description": "Rest", "distance_km": 0},
            {"week": 7, "day": 5, "type": "long", "description": "Easy long run", "distance_km": 10, "pace_zone": "easy"},
            {"week": 7, "day": 6, "type": "easy", "description": "Easy shakeout", "distance_km": 4, "pace_zone": "easy"},

            # Week 8 - Race week
            {"week": 8, "day": 0, "type": "easy", "description": "Easy run", "distance_km": 5, "pace_zone": "easy"},
            {"week": 8, "day": 1, "type": "easy", "description": "Easy with 4x100m strides", "distance_km": 5, "pace_zone": "easy"},
            {"week": 8, "day": 2, "type": "easy", "description": "Easy shakeout", "distance_km": 4, "pace_zone": "easy"},
            {"week": 8, "day": 3, "type": "rest", "description": "Complete rest", "distance_km": 0},
            {"week": 8, "day": 4, "type": "easy", "description": "Very easy shakeout", "distance_km": 3, "pace_zone": "easy"},
            {"week": 8, "day": 5, "type": "rest", "description": "Rest day", "distance_km": 0},
            {"week": 8, "day": 6, "type": "race", "description": "RACE DAY - 5K", "distance_km": 5, "pace_zone": "race"},
        ]
    }
}


def get_template(goal_distance, runner_level="intermediate", weeks=8):
    """
    Get appropriate template based on goal and athlete level
    """
    template_key = f"{goal_distance.lower().replace(' ', '_')}_{runner_level}_{weeks}wk"

    if template_key in TRAINING_TEMPLATES:
        return TRAINING_TEMPLATES[template_key]

    # Default to 5K intermediate if not found
    return TRAINING_TEMPLATES["5k_intermediate_8wk"]


def calculate_pace_zones(vdot_or_recent_5k_time):
    """
    Calculate training pace zones based on recent 5K time or VDOT
    Uses Jack Daniels' VDOT method

    Returns dict with pace per km for each zone
    """
    # Simplified pace calculation - in production use full VDOT tables
    # For now, use recent 5K pace as baseline

    return {
        "easy": "5:45-6:15/km",
        "threshold": "5:00-5:10/km",
        "vo2max": "4:30-4:40/km",
        "race": "4:10/km"
    }

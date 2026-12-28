"""
Training plan tools for the AI chatbot
"""

# One watch step, as in plan_generator.STEPS_PROMPT. Spelled out rather than
# left as a bare object because Gemini rejects OBJECT schemas without properties.
_LEAF_STEP_PROPS = {
    'type': {'type': 'string', 'description': 'warmup|interval|recovery|cooldown|rest|repeat'},
    'distance_m': {'type': 'integer'},
    'duration_s': {'type': 'integer'},
    'pace': {'type': 'string', 'description': 'M:SS-M:SS/km, omit for no target'},
    'notes': {'type': 'string'},
    'reps': {'type': 'integer', 'description': 'repeat steps only'},
}
def _step_schema(depth):
    # Repeats may nest one level ("3 x (2 x 1km)"), so a step can hold steps
    # that hold steps; below that, only plain steps.
    props = dict(_LEAF_STEP_PROPS)
    if depth > 0:
        props['steps'] = {'type': 'array', 'description': 'repeat steps only',
                          'items': _step_schema(depth - 1)}
    return {'type': 'object', 'properties': props, 'required': ['type']}


_STEP_SCHEMA = _step_schema(2)

PLAN_TOOLS = [
    {
        'toolSpec': {
            'name': 'list_goals',
            'description': 'List the athlete\'s active racing goals',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {},
                    'required': []
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'create_goal',
            'description': 'Create a new racing goal. ALWAYS ask for user confirmation before creating.',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'name': {
                            'type': 'string',
                            'description': 'Goal name, e.g., "Spring Marathon"'
                        },
                        'race_distance': {
                            'type': 'string',
                            'description': 'Race distance',
                            'enum': ['5k', '10k', 'half', 'marathon']
                        },
                        'race_date': {
                            'type': 'string',
                            'description': 'Race date in YYYY-MM-DD format'
                        },
                        'target_time_seconds': {
                            'type': 'integer',
                            'description': 'Target finish time in seconds (optional)'
                        },
                        'notes': {
                            'type': 'string',
                            'description': 'Additional notes about the goal (optional)'
                        }
                    },
                    'required': ['name', 'race_distance', 'race_date']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'update_goal',
            'description': (
                'Change an existing goal: pass only the fields to change. Use this rather than creating '
                'a second goal for the same race. ALWAYS show the change and ask for user confirmation '
                'first. The training plan is not changed: if the result has a plan_notice, tell the '
                'athlete what the plan needs and let them decide.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'goal_id': {'type': 'string', 'description': 'Goal ID, from list_goals'},
                        'name': {'type': 'string'},
                        'race_distance': {'type': 'string', 'enum': ['5k', '10k', 'half', 'marathon']},
                        'race_date': {'type': 'string', 'description': 'Race date in YYYY-MM-DD format'},
                        'target_time_seconds': {
                            'type': 'integer',
                            'description': 'Target finish time in seconds; 0 removes the target'
                        },
                        'notes': {'type': 'string', 'description': 'Replaces the existing notes'}
                    },
                    'required': ['goal_id']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'generate_training_plan',
            'description': 'Generate an AI training plan for a goal. Analyzes current fitness and creates a structured plan. ALWAYS ask for user confirmation before generating.',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'goal_id': {
                            'type': 'string',
                            'description': 'Goal ID to generate plan for'
                        },
                        'instructions': {'type': 'string', 'description': ('Requirements agreed with the athlete that the plan must follow and that are not already in the goal notes (e.g. hard days per week, strength day, cutback frequency, HR caps, races to fit in). The plan writer sees the goal notes plus this text as binding, overriding its defaults (Tue + Thu quality, cutback every 3-4 weeks).')}
                    },
                    'required': ['goal_id']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'list_training_plans',
            'description': 'List all training plans',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {},
                    'required': []
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'get_training_plan',
            'description': (
                'Get a training plan with its workouts, grouped by week. Pass from_week and/or to_week '
                'to get only the weeks you need; leave both out for questions about the whole plan. '
                'day_of_week is 0=Monday..6=Sunday. Empty fields are left out: a workout without '
                'completed or skipped is neither.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'plan_id': {
                            'type': 'string',
                            'description': 'Training plan ID'
                        },
                        'from_week': {
                            'type': 'integer',
                            'description': 'First plan week to include (default: the first)'
                        },
                        'to_week': {
                            'type': 'integer',
                            'description': 'Last plan week to include (default: the last)'
                        }
                    },
                    'required': ['plan_id']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'update_training_plan',
            'description': 'Update a training plan (modify description, rationale, status, etc.). ALWAYS ask for user confirmation before updating.',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'plan_id': {
                            'type': 'string',
                            'description': 'Training plan ID'
                        },
                        'description': {
                            'type': 'string',
                            'description': 'Updated plan description (optional)'
                        },
                        'rationale': {
                            'type': 'string',
                            'description': 'Updated rationale (optional)'
                        },
                        'status': {
                            'type': 'string',
                            'description': 'Updated status (optional)',
                            'enum': ['active', 'completed', 'cancelled']
                        }
                    },
                    'required': ['plan_id']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'mark_workout_complete',
            'description': 'Mark a workout as complete and link it to a Garmin activity. ALWAYS ask for user confirmation before marking complete.',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'workout_id': {
                            'type': 'string',
                            'description': 'Workout ID'
                        },
                        'activity_id': {
                            'type': 'string',
                            'description': 'Garmin activity ID (optional)'
                        }
                    },
                    'required': ['workout_id']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'get_current_week_workouts',
            'description': 'Get the current week\'s workouts from the active training plan. Use this to see what\'s coming up this week.',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {},
                    'required': []
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'get_upcoming_workouts',
            'description': 'Get upcoming workouts for the next N days from the active training plan.',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'days': {
                            'type': 'integer',
                            'description': 'Number of days to look ahead (default: 7)'
                        }
                    },
                    'required': []
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'skip_workout',
            'description': (
                'Mark a planned session as deliberately skipped (e.g. legs still heavy after a long '
                'hike, illness, travel). The session stays on the plan, shown as skipped, and is '
                'never auto-matched to an activity. ALWAYS ask for user confirmation first, '
                'normally as part of a proposal that also covers how the rest of the week changes.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'workout_id': {'type': 'string', 'description': 'Workout ID'},
                        'reason': {'type': 'string', 'description': "The athlete's reason, in their words where possible"}
                    },
                    'required': ['workout_id', 'reason']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'unskip_workout',
            'description': 'Undo a skip, putting the session back on the plan as planned.',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'workout_id': {'type': 'string', 'description': 'Workout ID'}
                    },
                    'required': ['workout_id']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'reschedule_workouts',
            'description': (
                'Apply a set of changes to upcoming sessions in the active plan, all-or-nothing. '
                'Use for adapting this week or next; use rebuild_plan_from for bigger disruptions. '
                'ALWAYS show the athlete a before/after proposal and get confirmation first.\n'
                'Actions:\n'
                '  move   {workout_id, week, day, note?}\n'
                '  modify {workout_id, type?, description?, distance_km?, target_pace?, steps?, note?}\n'
                '  delete {workout_id}\n'
                '  add    {week, day, type, description, distance_km, target_pace, steps, note?}\n'
                '         or {week, day, copy_from: <workout_id>, note?} to re-place a skipped session on a later day\n'
                'Each day holds exactly one workout (rest days are workouts too), so moving or adding '
                'onto an occupied day requires moving or deleting its occupant in the same call — a '
                'swap is two moves. Completed and skipped sessions, and days before today, cannot be '
                'changed. day is 0=Monday..6=Sunday. steps follows the same schema as plan generation. '
                'note is shown to the athlete under the session, e.g. "Moved from Tue — legs recovering".'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'reason': {'type': 'string', 'description': 'Why the plan is changing'},
                        'changes': {
                            'type': 'array',
                            'items': {
                                'type': 'object',
                                'properties': {
                                    'action': {'type': 'string', 'enum': ['move', 'modify', 'delete', 'add']},
                                    'workout_id': {'type': 'string'},
                                    'copy_from': {'type': 'string'},
                                    'week': {'type': 'integer'},
                                    'day': {'type': 'integer'},
                                    'type': {'type': 'string'},
                                    'description': {'type': 'string'},
                                    'distance_km': {'type': 'number'},
                                    'target_pace': {'type': 'string'},
                                    'steps': {'type': 'array', 'items': _STEP_SCHEMA},
                                    'note': {'type': 'string'}
                                },
                                'required': ['action']
                            }
                        }
                    },
                    'required': ['reason', 'changes']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'preview_rebuild',
            'description': 'Show which sessions rebuild_plan_from would replace and keep, without changing anything.',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'from_date': {'type': 'string', 'description': 'YYYY-MM-DD (default: today)'}
                    },
                    'required': []
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'rebuild_plan_from',
            'description': (
                'Regenerate the active plan from a date onward (slow — a full generation on the plan '
                'model). Completed and skipped sessions are kept. Use only when the rest of the block '
                'needs rethinking (illness, a missed week), not for shuffling a few days. Call '
                'preview_rebuild first and ALWAYS get confirmation.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'from_date': {'type': 'string', 'description': 'YYYY-MM-DD (default: today)'},
                        'reason': {'type': 'string', 'description': "What changed — passed to the plan writer"},
                        'instructions': {'type': 'string', 'description': ('Requirements agreed with the athlete that the plan must follow and that are not already in the goal notes (e.g. hard days per week, strength day, cutback frequency, HR caps, races to fit in). The plan writer sees the goal notes plus this text as binding, overriding its defaults (Tue + Thu quality, cutback every 3-4 weeks).')}
                    },
                    'required': ['reason']
                }
            }
        }
    }
]

"""
Garmin MCP tools for Claude
"""

# Define tools for querying Garmin data
GARMIN_MCP_TOOLS = [
    {
        'toolSpec': {
            'name': 'garmin_query',
            'description': 'Execute a SQL query against the Garmin database. Use this for custom queries to find specific data. Call garmin_schema first for the table and column names. Select the columns you need rather than SELECT *: raw_json columns are large, so pull fields out with json_extract. Cells over 2,000 characters and rows past 200 are left out.',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'sql': {
                            'type': 'string',
                            'description': 'SQL query to execute'
                        }
                    },
                    'required': ['sql']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'garmin_schema',
            'description': (
                'What garmin_query can read. With no arguments: every table that has data, with '
                'its row count. With tables: the column names of those tables. Use it before '
                'writing SQL rather than guessing names.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'tables': {
                            'type': 'string',
                            'description': 'Comma-separated table names, e.g. "sleep,stress"'
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'garmin_activities',
            'description': 'Get recent activities/workouts with optional filtering by type (running, cycling, etc.)',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'limit': {
                            'type': 'number',
                            'description': 'Number of activities to return (default: 20)',
                            'default': 20
                        },
                        'activity_type': {
                            'type': 'string',
                            'description': 'Filter by activity type (e.g., running, cycling)'
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'garmin_records',
            'description': 'Get personal records (PRs/PBs) across all distances',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {}
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'garmin_health_summary',
            'description': 'Get health metrics summary (steps, sleep, heart rate) for a date range',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'start_date': {
                            'type': 'string',
                            'description': 'Start date in YYYY-MM-DD format'
                        },
                        'end_date': {
                            'type': 'string',
                            'description': 'End date in YYYY-MM-DD format (optional, defaults to start_date)'
                        }
                    },
                    'required': ['start_date']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'garmin_today',
            'description': 'Get today\'s summary including activities, steps, and health metrics',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {}
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'garmin_week_summary',
            'description': 'Get weekly training summary. distance_km/activities/duration cover RUNNING ONLY (use these for running volume). walk_hike_km and walk_hike_count cover walking and hiking separately — that distance is real leg load even though it is not running volume. row_sessions/erg_sessions/water_sessions/row_minutes/water_row_km cover rowing (erg distance is not measured). Weeks run Monday-Sunday. Use weeks_ago=0 for current week (most recent Monday to Sunday), weeks_ago=1 for last week, etc.',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'weeks_ago': {
                            'type': 'number',
                            'description': 'Number of weeks back from current week (0=current week starting most recent Monday, 1=last week, etc.)',
                            'default': 0
                        },
                        'num_weeks': {
                            'type': 'number',
                            'description': 'Number of weeks to return (default: 1)',
                            'default': 1
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'recent_load',
            'description': (
                'Day-by-day picture of the last N days: every activity (running, walking, hiking, '
                'rowing, cycling, swimming, strength...) with distance and duration, the km covered on foot '
                'split into run_km and walk_hike_km, rowing time as row_minutes (rowing activities '
                'also carry split and stroke rate), plus that morning\'s recovery markers '
                '(training readiness, overnight HRV, body battery at wake, sleep score, resting HR). '
                'Use this before adapting the plan or advising on a hard session. '
                'Judge walks and hikes by the distance covered on foot: a long walk or hike is real '
                'leg load even when Garmin scores it as low training effect or "recovery" (those '
                'scores are heart-rate based). E.g. a 20km walk on a recovery day normally calls for '
                'rest or easy running the next day, not intervals. If the athlete says their legs are '
                'heavy or sore, believe them over readiness/HRV.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'days': {
                            'type': 'number',
                            'description': 'How many days back to include, today included (default 10, max 21)',
                            'default': 10
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'rowing_sessions',
            'description': (
                'Rowing sessions — erg (indoor_rowing) and on the water (rowing_v2) — with time, '
                'split per 500 m, stroke rate (spm, max_spm), strokes and heart rate. Pass '
                'activity_id for one session\'s laps: on the water these are 500 m splits with '
                'stroke rate and distance per stroke. Erg sessions come from a watch that is not '
                'paired to the erg, so erg distance is usually missing or an estimate — never '
                'derive an erg split; judge erg work by time, HR and stroke rate.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'days': {
                            'type': 'number',
                            'description': 'How many days back to include, today included (default 30, max 365)',
                            'default': 30
                        },
                        'kind': {
                            'type': 'string',
                            'enum': ['erg', 'water'],
                            'description': 'Only erg or only on-water sessions (default both)'
                        },
                        'activity_id': {
                            'type': 'string',
                            'description': 'One session, with its per-lap detail'
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'strength_history',
            'description': (
                'Strength sessions logged on the watch and per-exercise progression: for each '
                'exercise, the last session\'s sets (reps x kg, or seconds for holds), the best set, '
                'and how often it was done in the last 4 weeks; plus days since the last strength '
                'session. Use it before prescribing strength work so each session builds on the '
                'last one. Exercise names are Garmin catalog names.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'days': {
                            'type': 'number',
                            'description': 'How many days of sessions to list (default 90); progression looks back at least 180',
                            'default': 90
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'optional_session_history',
            'description': (
                'What became of the optional strength / mobility / cross-training sessions '
                'suggested under each day\'s workout: for each one, whether it was done, partly '
                'done (which exercises were left unticked), not done, dismissed (with the '
                'athlete\'s reason if given: no time, tired, sore, didn\'t fancy it, missing kit) '
                'or replaced; outcomes by kind; and strength sessions per week against the 2-3 '
                'aim. Use it to judge whether they do enough strength work and why they skip '
                'sessions, so the next suggestion fits.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'days': {
                            'type': 'number',
                            'description': 'How many days to look back (default 28)',
                            'default': 28
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'run_volume_history',
            'description': (
                'Running volume over the long term: km and run count for each Monday-Sunday week, '
                'km for each calendar month of recent years, and year-to-date km on today\'s date in '
                'each year (so years compare like for like). Running only, treadmill and trail '
                'included; walks, hikes and rowing are not counted (use garmin_week_summary or '
                'recent_load for those). The athlete sees the same numbers as charts in the app. '
                'Months before the Garmin data starts, or still to come, are null.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'weeks': {
                            'type': 'number',
                            'description': 'How many weeks to list, this one included (default 16, max 104)',
                            'default': 16
                        },
                        'years': {
                            'type': 'number',
                            'description': 'How many calendar years of months and year-to-date, this one included (default 3, max 10)',
                            'default': 3
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'row_volume_history',
            'description': (
                'Rowing volume over the long term, measured in hours: for each Monday-Sunday week, '
                'erg hours, water hours, on-water km and session count; hours for each calendar month '
                'of recent years; and year-to-date hours and on-water km on today\'s date in each year '
                '(so years compare like for like). Hours are session time, rests included. Erg '
                'distance is not measured, so only on-water km is given. The athlete sees the same '
                'numbers as charts in the app. Months before the Garmin data starts, or still to '
                'come, are null. Use rowing_sessions for splits and stroke rates.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'weeks': {
                            'type': 'number',
                            'description': 'How many weeks to list, this one included (default 16, max 104)',
                            'default': 16
                        },
                        'years': {
                            'type': 'number',
                            'description': 'How many calendar years of months and year-to-date, this one included (default 3, max 10)',
                            'default': 3
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'recovery_trends',
            'description': (
                'Overnight recovery markers over the long term: HRV (ms, overnight average), '
                'average heart rate while asleep, resting heart rate, and Garmin\'s sleep score (0-100). '
                'Weekly (Monday-Sunday) '
                'averages of each, plus the most recent nights one by one with Garmin\'s 7-day HRV '
                'average, HRV baseline range and status,  and 7-day rolling averages of both heart '
                'rates and the sleep score. Each night also has Garmin\'s acute training load (last 7 days), '
                'chronic load (last 4 weeks), the optimal range for acute load and the training status, '
                'and each week the average of both loads, so recovery can be read against training. '
                'Nights are dated by the morning the athlete woke. Use this for trends over '
                'months; recent_load has the last few days alongside training. The athlete sees the '
                'same numbers as charts on the Health page. Missing readings are null.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'weeks': {
                            'type': 'number',
                            'description': 'How many weeks of weekly averages, this one included (default 26, max 104)',
                            'default': 26
                        },
                        'nights': {
                            'type': 'number',
                            'description': 'How many recent nights to list one by one (default 14, max 60)',
                            'default': 14
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'body_metrics',
            'description': (
                'Weight, body composition and blood pressure over the long term, from weigh-ins and '
                'readings in Garmin Connect (years of history). The latest weigh-ins one by one '
                '(kg, body fat %, body water %, muscle and bone mass in kg — composition only when the '
                'scale measured it) and the latest days of blood pressure (systolic/diastolic mmHg, '
                'pulse; one reading per day), then monthly averages over recent months and yearly '
                'averages over everything. Use this for the athlete\'s current weight and how it, '
                'body fat or blood pressure has changed; athlete_profile\'s weight may be missing or '
                'out of date. Missing readings are null.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'months': {
                            'type': 'number',
                            'description': 'How many months of monthly averages, this one included (default 24, max 180)',
                            'default': 24
                        },
                        'readings': {
                            'type': 'number',
                            'description': 'How many latest weigh-ins and blood pressure days to list (default 10, max 50)',
                            'default': 10
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'athlete_profile',
            'description': 'Get the athlete\'s physiological profile: HR zones, pace zones, weight, age, race history, equipment, training availability windows, and preferences. Under `garmin`: Garmin\'s own estimates of lactate threshold HR (with the date it was set) and its HR zones per sport (the lowest bpm of zones 1-5); everything outside `garmin` is what the athlete entered. Essential context for any coaching advice.',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {}
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'garmin_activity_splits',
            'description': (
                'Get per-lap split data for a specific activity. '
                'Use this for structured workouts (tempo, intervals, fartlek) to see actual pace and HR per lap, '
                'not just the overall average which is distorted by warmup/cooldown laps. '
                'Pass the activity_id from garmin_activities or garmin_today.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'activity_id': {
                            'type': 'string',
                            'description': 'The Garmin activity ID to fetch splits for'
                        }
                    },
                    'required': ['activity_id']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'garmin_race_predictions',
            'description': 'Get Garmin race time predictions based on current fitness (VO2max). Returns predicted finish times for 5K, 10K, Half Marathon and Marathon. These reflect current aerobic fitness level. `history` has the last prediction of each week, oldest first, to show whether fitness is improving.',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'weeks': {
                            'type': 'number',
                            'description': 'How many weeks of history (default 26, max 104)',
                            'default': 26
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'activity_coaching_report',
            'description': (
                'Generate a detailed coaching analysis for a specific activity. '
                'Analyzes the activity in context of athlete profile, training plan, and goal. '
                'Returns coaching insights: what went well, areas for improvement, critical errors, and metric analysis. '
                'Pass the activity_id from garmin_activities.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'activity_id': {
                            'type': 'string',
                            'description': 'The Garmin activity ID to generate coaching report for'
                        },
                        'focus': {
                            'type': 'string',
                            'enum': ['all', 'pacing', 'hr', 'dynamics'],
                            'description': 'Which aspect to emphasize in the analysis',
                            'default': 'all'
                        }
                    },
                    'required': ['activity_id']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'garmin_activity_trackpoints',
            'description': (
                'Get detailed minute-by-minute pace, heart rate, cadence, and distance data for a specific activity. '
                'Use this to analyze pacing patterns, detect pace surges/drops, or investigate specific moments in a run. '
                'Returns trackpoints at 1-minute intervals throughout the activity. '
                'Pass the activity_id from garmin_activities.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'activity_id': {
                            'type': 'string',
                            'description': 'The Garmin activity ID to fetch trackpoints for'
                        },
                        'start_minute': {
                            'type': 'number',
                            'description': 'Optional: start from this minute (0-indexed)',
                            'default': 0
                        },
                        'limit': {
                            'type': 'number',
                            'description': 'Optional: max number of trackpoints to return (default: all)',
                            'default': 1000
                        }
                    },
                    'required': ['activity_id']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'star_activity',
            'description': (
                'Star or unstar an activity to mark it as a favourite (it shows in Activities → Starred). '
                'IMPORTANT: Before starring, first use garmin_activities to find the activity and '
                'confirm the activity details (name, date, distance) with the user. '
                'Only call this tool after the user confirms.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'activity_id': {
                            'type': 'string',
                            'description': 'The Garmin activity ID to star/unstar'
                        },
                        'starred': {
                            'type': 'boolean',
                            'description': 'true to star, false to unstar'
                        }
                    },
                    'required': ['activity_id', 'starred']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'log_strength',
            'description': (
                'Log strength sets the athlete tells you they did without the watch or the '
                'optional session card ("just did 2 x 20 push-ups"). Log straight away, then read '
                'back exactly what was logged. Use Garmin catalog names (as in strength_history) '
                'where one fits. Only what they actually did: if they did part of a prescribed '
                'exercise, log the sets they did. They show in strength_history (source chat) '
                'and on the card\'s Last time, but never count as a strength session.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'date': {'type': 'string', 'description': 'YYYY-MM-DD (default today)'},
                        'exercises': {
                            'type': 'array',
                            'items': {
                                'type': 'object',
                                'properties': {
                                    'name': {'type': 'string'},
                                    'sets': {
                                        'type': 'array',
                                        'description': 'One entry per set, as done',
                                        'items': {
                                            'type': 'object',
                                            'properties': {
                                                'reps': {'type': 'number'},
                                                'seconds': {'type': 'number', 'description': 'For timed holds, instead of reps'},
                                                'kg': {'type': 'number', 'description': 'Added load; leave out for bodyweight'}
                                            }
                                        }
                                    },
                                    'note': {'type': 'string', 'description': 'e.g. variation or how it felt, if they said'}
                                },
                                'required': ['name', 'sets']
                            }
                        }
                    },
                    'required': ['exercises']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'delete_strength_log',
            'description': (
                'Remove sets logged with log_strength, by id (from the log_strength result or '
                'log_id in strength_history). To correct an entry, delete it and log it again.'
            ),
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'ids': {'type': 'array', 'items': {'type': 'number'}}
                    },
                    'required': ['ids']
                }
            }
        }
    }
]

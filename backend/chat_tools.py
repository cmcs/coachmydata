"""
Tool definitions for Claude to query Garmin data
"""

# Tool definitions in Bedrock format
CHAT_TOOLS = [
    {
        'toolSpec': {
            'name': 'get_recent_activities',
            'description': 'Get the user\'s recent activities/workouts from Garmin. Returns details like distance, duration, pace, heart rate, and elevation.',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'limit': {
                            'type': 'number',
                            'description': 'Maximum number of activities to return (default: 10)',
                            'default': 10
                        },
                        'activity_type': {
                            'type': 'string',
                            'description': 'Filter by activity type (e.g., "running", "cycling", "swimming")',
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'get_activity_by_date',
            'description': 'Get activities from a specific date or date range',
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
                            'description': 'Optional end date in YYYY-MM-DD format'
                        }
                    },
                    'required': ['start_date']
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'get_weekly_summary',
            'description': 'Get summary statistics for the past week including total activities, distance, duration, and elevation gain',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'weeks_ago': {
                            'type': 'number',
                            'description': 'How many weeks ago (0 = this week, 1 = last week, etc)',
                            'default': 0
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'get_personal_records',
            'description': 'Get the user\'s personal records (PRs/PBs) across different distances like 5K, 10K, half marathon, marathon',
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
            'name': 'get_health_metrics',
            'description': 'Get current health metrics like resting heart rate, sleep hours, steps, HRV, body battery',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'date': {
                            'type': 'string',
                            'description': 'Specific date in YYYY-MM-DD format (default: today)'
                        }
                    }
                }
            }
        }
    },
    {
        'toolSpec': {
            'name': 'search_activities',
            'description': 'Search for activities matching specific criteria like distance range, duration, or pace',
            'inputSchema': {
                'json': {
                    'type': 'object',
                    'properties': {
                        'min_distance_km': {
                            'type': 'number',
                            'description': 'Minimum distance in kilometers'
                        },
                        'max_distance_km': {
                            'type': 'number',
                            'description': 'Maximum distance in kilometers'
                        },
                        'min_duration_minutes': {
                            'type': 'number',
                            'description': 'Minimum duration in minutes'
                        },
                        'activity_type': {
                            'type': 'string',
                            'description': 'Activity type filter'
                        },
                        'limit': {
                            'type': 'number',
                            'description': 'Maximum results',
                            'default': 10
                        }
                    }
                }
            }
        }
    }
]

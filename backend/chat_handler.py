"""
Chat handler - executes tools and manages conversations
"""
from datetime import datetime, timedelta
from garmin_router import GarminRouter


class ChatHandler:
    """Handles tool execution for chat"""

    def __init__(self, user, user_settings, db_session):
        self.user = user
        self.router = GarminRouter(user, user_settings)
        self.db = db_session

    def execute_tool(self, tool_name, tool_input):
        """Execute a tool and return results"""

        if tool_name == 'get_recent_activities':
            limit = tool_input.get('limit', 10)
            activity_type = tool_input.get('activity_type')

            activities = self.router.get_recent_activities(limit=limit)

            # Filter by type if specified
            if activity_type:
                activities = [a for a in activities if a['type'].lower() == activity_type.lower()]

            return {'activities': activities}

        elif tool_name == 'get_activity_by_date':
            start_date = tool_input['start_date']
            end_date = tool_input.get('end_date', start_date)

            activities = self.router.get_activities_by_date_range(start_date, end_date)
            return {'activities': activities}

        elif tool_name == 'get_weekly_summary':
            weeks_ago = tool_input.get('weeks_ago', 0)
            summary = self.router.get_weekly_summary_offset(weeks_ago)
            return summary

        elif tool_name == 'get_personal_records':
            prs = self.router.get_personal_records()
            return {'personal_records': prs}

        elif tool_name == 'get_health_metrics':
            date = tool_input.get('date')
            if date:
                metrics = self.router.get_health_metrics_for_date(date)
            else:
                metrics = self.router.get_todays_health()
            return metrics

        elif tool_name == 'search_activities':
            results = self.router.search_activities(
                min_distance_km=tool_input.get('min_distance_km'),
                max_distance_km=tool_input.get('max_distance_km'),
                min_duration_minutes=tool_input.get('min_duration_minutes'),
                activity_type=tool_input.get('activity_type'),
                limit=tool_input.get('limit', 10)
            )
            return {'activities': results}

        else:
            raise ValueError(f"Unknown tool: {tool_name}")

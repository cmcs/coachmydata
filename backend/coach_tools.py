"""The coach's tools, as one list and one way to run them: the app's chat and
Claude Code (mcp_server.py) both use these, so each can do what the other can"""
from mcp_handler import MCPHandler
from mcp_tools import GARMIN_MCP_TOOLS
from nutrition_handler import MUTATING_TOOLS as NUTRITION_CHANGES, NutritionToolHandler
from nutrition_tools import NUTRITION_TOOLS
from plan_handler import MUTATING_TOOLS as PLAN_CHANGES, PlanToolHandler
from plan_tools import PLAN_TOOLS

TOOLS = GARMIN_MCP_TOOLS + PLAN_TOOLS + NUTRITION_TOOLS
STRENGTH_CHANGES = {'log_strength', 'delete_strength_log'}


def _names(tools):
    return {t['toolSpec']['name'] for t in tools}


_PLAN, _NUTRITION = _names(PLAN_TOOLS), _names(NUTRITION_TOOLS)


class CoachTools:
    """Runs the tools for one athlete, and notes what they changed"""

    def __init__(self, user, settings):
        self.garmin = MCPHandler(user, settings)
        self.plan = PlanToolHandler(user, settings)
        self.nutrition = NutritionToolHandler(user, settings)
        self.plan_changed = self.nutrition_changed = self.strength_logged = False

    @property
    def changed(self):
        return self.plan_changed or self.nutrition_changed or self.strength_logged

    def run(self, name, tool_input):
        handler = self.plan if name in _PLAN else self.nutrition if name in _NUTRITION else self.garmin
        result = handler.execute_tool(name, tool_input)
        if isinstance(result, dict) and result.get('success'):
            self.plan_changed |= name in PLAN_CHANGES
            self.nutrition_changed |= name in NUTRITION_CHANGES
            self.strength_logged |= name in STRENGTH_CHANGES
        return result

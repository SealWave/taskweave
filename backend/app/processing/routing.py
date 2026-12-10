"""
Routing — legacy module kept for import compatibility.

Bot synthesis is now handled by the Agent Orchestration Layer
(BotPlanner + BotBuilder agents). Random scoring removed.
"""


def evaluate_subtasks_for_bots():
    """
    No-op — legacy random bot scoring disabled.
    Real bot creation is done by BotPlanner + BotBuilder agents.
    """
    pass

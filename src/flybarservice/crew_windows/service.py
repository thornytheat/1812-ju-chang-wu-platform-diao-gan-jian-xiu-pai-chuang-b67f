from .contracts import flybar_CrewPlan
from .errors import flybar_error_profile, flybar_ticket_minutes
from .solver import flybar_solve

# 全班预计超时（分钟）默认上限：允许短窗承担有限的预期挤占，但必须显式封顶。
flybar_OVERTIME_CAP = 12.0


def flybar_build_crew_plan(candidates, signals, model, replay, board, decision_at,
                           overtime_cap=flybar_OVERTIME_CAP, unavailable=frozenset()):
    profile = flybar_error_profile(model, (replay.fit, replay.calibration, replay.audit),
                                   decision_at)
    minutes_map = {}
    for candidate in candidates:
        ticket = flybar_ticket_minutes(candidate, signals[candidate.reference], model, profile, True)
        minutes_map[candidate.reference] = ticket
    candidates_by_ref = {candidate.reference: candidate for candidate in candidates}
    queue, total_overrun, crew_minutes = flybar_solve(
        minutes_map, candidates_by_ref, board, float(overtime_cap), frozenset(unavailable))
    crew_busy = tuple((crew.crew, crew_minutes.get(crew.crew, 0)) for crew in board.crews)
    return flybar_CrewPlan(float(overtime_cap), total_overrun, queue, crew_busy,
                           board.board_revision, profile)


def flybar_plan_invariants(plan):
    """签发前对账：超时封顶、无重叠、无拆单、待复核不占空档。"""
    issues = []
    if plan.expected_overrun > plan.overtime_cap + 1e-9:
        issues.append('OVERTIME_CAP_BREACHED')
    scheduled = [item for item in plan.queue if item.state == 'scheduled']
    refs = [item.reference for item in scheduled]
    if len(refs) != len(set(refs)):
        issues.append('DUPLICATE_PLACEMENT')
    by_crew: dict[str, list] = {}
    for item in scheduled:
        by_crew.setdefault(item.placement.crew, []).append(item.placement)
    for crew_name, placements in by_crew.items():
        placements.sort(key=lambda placement: placement.start)
        for earlier, later in zip(placements, placements[1:]):
            if later.start < earlier.end:
                issues.append(f'CREW_OVERLAP:{crew_name}')
    manual_busy = [item.reference for item in plan.queue
                   if item.state == 'manual' and item.placement is not None]
    if manual_busy:
        issues.append('REVIEW_TICKET_OCCUPIES_WINDOW')
    if any(item.state == 'scheduled' and item.minutes <= 0 for item in plan.queue):
        issues.append('ZERO_MINUTE_PLACEMENT')
    return {'healthy': not issues, 'violations': issues,
            'scheduled': len(scheduled), 'expected_overrun': plan.expected_overrun}

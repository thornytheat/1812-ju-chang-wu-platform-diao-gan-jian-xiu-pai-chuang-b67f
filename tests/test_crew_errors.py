from dataclasses import replace
from datetime import timedelta

import pytest

from flybarservice.crew_windows.errors import flybar_error_profile, flybar_quantile, flybar_ticket_minutes
from flybarservice.crew_windows import flybar_build_crew_plan, flybar_plan_invariants


def test_quantile_uses_rank_ceil_convention():
    assert flybar_quantile([1, 2, 3, 4, 5], .8) == 5
    assert flybar_quantile([3, 1, 2], .5) == 2
    with pytest.raises(ValueError):
        flybar_quantile([], .5)


def test_error_profile_uses_only_matured_visible_records(session):
    # 回放三窗内的成熟、未截尾、收件不晚于决策时点记录才进入误差估算。
    profile = flybar_error_profile(
        session.model, (session.replay.fit, session.replay.calibration, session.replay.audit),
        session.clock.scored)
    expected = sum(1 for window in (session.replay.fit, session.replay.calibration, session.replay.audit)
                   for row in window.booked
                   if row.outcome is not None and not row.censored
                   and row.received <= session.clock.scored)
    assert profile.samples == expected
    assert profile.samples >= 12
    assert profile.quantile80_residual >= 0


def test_late_completion_record_is_excluded_from_error_estimate(session):
    # TRAP-23 对应规则：晚到的完工记录（收件晚于当班决策时点）不计入当班误差。
    baseline = flybar_error_profile(
        session.model, (session.replay.fit, session.replay.calibration, session.replay.audit),
        session.clock.scored)
    matured = next(row for window in (session.replay.fit, session.replay.calibration, session.replay.audit)
                   for row in window.booked
                   if row.outcome is not None and not row.censored
                   and row.received <= session.clock.scored)
    late = replace(matured, received=session.clock.scored + timedelta(hours=1), outcome=999.0)
    augmented = (session.replay.fit,
                 replace(session.replay.calibration,
                         booked=session.replay.calibration.booked + (late,)),
                 session.replay.audit)
    shifted = flybar_error_profile(session.model, augmented, session.clock.scored)
    assert shifted.samples == baseline.samples
    assert shifted.quantile80_residual == pytest.approx(baseline.quantile80_residual)
    # 但在更晚的决策时点，该记录已收件，应当进入估算并改变结果。
    later = flybar_error_profile(session.model, augmented,
                                 session.clock.scored + timedelta(hours=2))
    assert later.samples == baseline.samples + 1


def test_ticket_minutes_apply_safe_buffer_from_quantile(session):
    profile = flybar_error_profile(
        session.model, (session.replay.fit, session.replay.calibration, session.replay.audit),
        session.clock.scored)
    candidate = next(item for item in session.candidates if not item.reasons)
    ticket = flybar_ticket_minutes(candidate, session.live_signals[candidate.reference],
                                   session.model, profile, True)
    from math import ceil
    raw = session.model.predict(session.live_signals[candidate.reference].number)
    assert ticket.plan_minutes == ticket.safe_minutes
    assert ticket.plan_minutes == max(1, ceil(raw + profile.quantile80_residual))
    assert ticket.point_minutes == pytest.approx(max(0., raw + profile.bias))
    assert ticket.eligible and ticket.block_reasons == ()


def test_ticket_minutes_inherit_review_and_threshold_blocks(session):
    profile = flybar_error_profile(
        session.model, (session.replay.fit, session.replay.calibration, session.replay.audit),
        session.clock.scored)
    held_candidate = next(item for item in session.candidates if item.reasons)
    held_ticket = flybar_ticket_minutes(held_candidate, session.live_signals[held_candidate.reference],
                                        session.model, profile, True)
    assert not held_ticket.eligible
    assert held_ticket.block_reasons == held_candidate.reasons

    low_candidate = replace(next(item for item in session.candidates if not item.reasons),
                            prediction=5.0, cutoff=11.0)
    low_ticket = flybar_ticket_minutes(low_candidate, session.live_signals[low_candidate.reference],
                                       session.model, profile, True)
    assert not low_ticket.eligible
    assert 'BELOW_ACTION_THRESHOLD' in low_ticket.block_reasons


def test_full_crew_plan_respects_overtime_cap_and_invariants(session):
    plan = flybar_build_crew_plan(session.candidates, session.live_signals, session.model,
                                  session.replay, session.board, session.clock.scored)
    audit = flybar_plan_invariants(plan)
    assert audit['healthy']
    assert plan.expected_overrun <= plan.overtime_cap + 1e-9
    scheduled = [item for item in plan.queue if item.state == 'scheduled']
    # 待复核单据绝不占用空档。
    assert all(item.placement is None for item in plan.queue if item.state == 'manual')
    # 同班组检修时段两两不重叠。
    by_crew = {}
    for item in scheduled:
        by_crew.setdefault(item.placement.crew, []).append(item.placement)
    for placements in by_crew.values():
        placements.sort(key=lambda placement: placement.start)
        for earlier, later in zip(placements, placements[1:]):
            assert later.start >= earlier.end


def test_tightening_overtime_cap_never_increases_scheduled_count(session):
    loose = flybar_build_crew_plan(session.candidates, session.live_signals, session.model,
                                   session.replay, session.board, session.clock.scored, 1000.0)
    tight = flybar_build_crew_plan(session.candidates, session.live_signals, session.model,
                                   session.replay, session.board, session.clock.scored, 0.0)
    count = lambda plan: sum(item.state == 'scheduled' for item in plan.queue)
    assert count(tight) <= count(loose)
    assert tight.expected_overrun <= 1e-9
    assert flybar_plan_invariants(tight)['healthy']


def test_unavailable_area_routes_tickets_to_held(session):
    plan = flybar_build_crew_plan(session.candidates, session.live_signals, session.model,
                                  session.replay, session.board, session.clock.scored,
                                  unavailable=frozenset(['台口吊杆']))
    assert all(item.state != 'scheduled' or item.placement.crew != '甲班' for item in plan.queue)
    assert any(item.state == 'held' for item in plan.queue)
    assert flybar_plan_invariants(plan)['healthy']

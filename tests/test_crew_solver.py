from datetime import datetime

import pytest

from flybarservice.crew_windows.contracts import (
    flybar_CrewGap, flybar_CrewRoster, flybar_RehearsalBoard, flybar_TicketMinutes)
from flybarservice.crew_windows.solver import flybar_earliest_fit, flybar_crew_frontier, flybar_solve
from flybarservice.rehearsal_gate.contracts import flybar_Candidate

flybar_T0 = '2025-12-28T09:00:00+08:00'


def flybar_gap(window_id, start, end):
    return flybar_CrewGap(window_id, datetime.fromisoformat(start), datetime.fromisoformat(end))


def flybar_board(gaps_by_crew):
    crews = []
    for index, (crew, areas, gaps) in enumerate(gaps_by_crew):
        crews.append(flybar_CrewRoster(crew, tuple(areas), tuple(gaps)))
    return flybar_RehearsalBoard(1, datetime.fromisoformat('2025-12-27T18:00:00+08:00'), tuple(crews))


def flybar_candidate(reference, area='台口吊杆', reasons=(), cutoff=11.0, prediction=20.0):
    return flybar_Candidate(reference, area, prediction, (15., 25.), 20, 1.0, tuple(reasons),
                            cutoff, (), 30, 1)


def flybar_ticket(reference, plan, point, area='台口吊杆'):
    return flybar_TicketMinutes(reference, area, point - .1, float(point), plan, plan, True, ())


def test_earliest_fit_walks_around_busy_intervals():
    gap = flybar_gap('A', '2025-12-28T09:00:00+08:00', '2025-12-28T10:00:00+08:00')
    busy = [(datetime.fromisoformat('2025-12-28T09:00:00+08:00'),
             datetime.fromisoformat('2025-12-28T09:20:00+08:00'))]
    start, end = flybar_earliest_fit(gap, busy, 20)
    assert start.isoformat() == '2025-12-28T09:20:00+08:00'
    assert end.isoformat() == '2025-12-28T09:40:00+08:00'
    assert flybar_earliest_fit(gap, busy, 45) is None


def test_ticket_cannot_split_across_two_gaps():
    # 单个 25 分钟的单据，两个空档各自只有 20 分钟，无法整块放入。
    board = flybar_board([
        ('甲班', ['台口吊杆'], [flybar_gap('A', '2025-12-28T09:00:00+08:00', '2025-12-28T09:20:00+08:00'),
                           flybar_gap('B', '2025-12-28T10:00:00+08:00', '2025-12-28T10:20:00+08:00')])])
    minutes = {'T1': flybar_ticket('T1', 25, 24.0)}
    queue, overrun, _ = flybar_solve(minutes, {'T1': flybar_candidate('T1')}, board, 0)
    assert queue[0].state == 'waiting'
    assert queue[0].resolution == ('NO_FIT_WINDOW',)
    assert overrun == 0.


def test_overlapping_crew_gaps_never_get_overlapping_work():
    # 同一班组两个重叠空档，两张 20 分钟单据；检修时段仍不得重叠。
    board = flybar_board([
        ('甲班', ['台口吊杆'], [flybar_gap('A', '2025-12-28T09:00:00+08:00', '2025-12-28T09:30:00+08:00'),
                           flybar_gap('B', '2025-12-28T09:10:00+08:00', '2025-12-28T09:50:00+08:00')])])
    minutes = {'T1': flybar_ticket('T1', 20, 20.0), 'T2': flybar_ticket('T2', 20, 20.0)}
    queue, _, _ = flybar_solve(minutes, {'T1': flybar_candidate('T1'), 'T2': flybar_candidate('T2')}, board, 0)
    scheduled = [item.placement for item in queue if item.state == 'scheduled']
    assert len(scheduled) == 2
    scheduled.sort(key=lambda placement: placement.start)
    assert scheduled[0].end <= scheduled[1].start


def test_overtime_cap_gates_short_window_placement():
    # 空档 30 分钟，单据安全占用 20 分钟可放入，但均值点估计 35 分钟 -> 预计挤占 5 分钟。
    board = flybar_board([
        ('甲班', ['台口吊杆'], [flybar_gap('A', '2025-12-28T09:00:00+08:00', '2025-12-28T09:30:00+08:00')])])
    minutes = {'T1': flybar_ticket('T1', 20, 35.0)}
    blocked, blocked_overrun, _ = flybar_solve(minutes, {'T1': flybar_candidate('T1')}, board, 4.9)
    assert blocked[0].state == 'waiting' and blocked_overrun == 0.
    allowed, overrun, _ = flybar_solve(minutes, {'T1': flybar_candidate('T1')}, board, 5.0)
    assert allowed[0].state == 'scheduled'
    assert overrun == pytest.approx(5.0)
    assert allowed[0].placement.expected_overrun == pytest.approx(5.0)


def test_maximum_tickets_wins_then_minimum_overrun_breaks_tie():
    # 两个班组各有短窗；短窗会产生超时，验证先比排入单数再比总超时。
    board = flybar_board([
        ('甲班', ['台口吊杆'], [flybar_gap('A', '2025-12-28T09:00:00+08:00', '2025-12-28T09:30:00+08:00')]),
        ('乙班', ['中台吊杆'], [flybar_gap('B', '2025-12-28T09:00:00+08:00', '2025-12-28T09:30:00+08:00')])])
    minutes = {
        'T1': flybar_ticket('T1', 20, 35.0, '台口吊杆'),
        'T2': flybar_ticket('T2', 20, 31.0, '中台吊杆')}
    candidates = {'T1': flybar_candidate('T1', '台口吊杆'), 'T2': flybar_candidate('T2', '中台吊杆')}
    tight, tight_overrun, _ = flybar_solve(minutes, candidates, board, 4.0)
    assert sum(item.state == 'scheduled' for item in tight) == 1
    relaxed, relaxed_overrun, _ = flybar_solve(minutes, candidates, board, 10.0)
    assert sum(item.state == 'scheduled' for item in relaxed) == 2
    # T1 挤占 35-30=5，T2 挤占 31-30=1，合计 6 分钟。
    assert relaxed_overrun == pytest.approx(6.0)


def test_manual_tickets_stay_in_review_and_never_occupy_windows():
    board = flybar_board([
        ('甲班', ['台口吊杆'], [flybar_gap('A', '2025-12-28T09:00:00+08:00', '2025-12-28T12:00:00+08:00')])])
    candidate = flybar_candidate('T1', reasons=('NOLOAD_CONFIRMED_MISSING',))
    minutes = {'T1': flybar_ticket('T1', 20, 20.0)}
    queue, overrun, crew_minutes = flybar_solve(minutes, {'T1': candidate}, board, 100)
    item = queue[0]
    assert item.state == 'manual' and item.placement is None and item.minutes == 0
    assert item.resolution == ('NOLOAD_CONFIRMED_MISSING',)
    assert crew_minutes == {} and overrun == 0.


def test_monitor_held_and_no_fit_states_are_distinct():
    board = flybar_board([
        ('甲班', ['台口吊杆'], [flybar_gap('A', '2025-12-28T09:00:00+08:00', '2025-12-28T12:00:00+08:00')]),
        ('乙班', ['中台吊杆'], [flybar_gap('B', '2025-12-28T09:00:00+08:00', '2025-12-28T12:00:00+08:00')]),
        ('丙班', ['后台吊杆'], [flybar_gap('C', '2025-12-28T09:00:00+08:00', '2025-12-28T09:05:00+08:00')])])
    monitor_candidate = flybar_candidate('M', area='中台吊杆', prediction=5.0, cutoff=11.0)
    held_candidate = flybar_candidate('H', area='台口吊杆')
    nofit_candidate = flybar_candidate('N', area='后台吊杆')
    minutes = {
        'M': flybar_ticket('M', 20, 20.0, '中台吊杆'),
        'H': flybar_ticket('H', 20, 20.0, '台口吊杆'),
        'N': flybar_ticket('N', 20, 20.0, '后台吊杆')}
    candidates = {'M': monitor_candidate, 'H': held_candidate, 'N': nofit_candidate}
    queue, _, _ = flybar_solve(minutes, candidates, board, 0, unavailable=frozenset(['台口吊杆']))
    states = {item.reference: item.state for item in queue}
    assert states == {'M': 'monitor', 'H': 'held', 'N': 'waiting'}


def test_crew_frontier_is_pareto_efficient():
    board = flybar_board([
        ('甲班', ['台口吊杆'], [flybar_gap('A', '2025-12-28T09:00:00+08:00', '2025-12-28T09:30:00+08:00')])])
    crew = board.crews[0]
    jobs = [{'reference': 'T1', 'ticket': flybar_ticket('T1', 20, 35.0)}]
    frontier = flybar_crew_frontier(jobs, crew, 100, 1e-9)
    # 同一班组应同时给出“不排入（0 单 0 超时）”和“排入（1 单 5 超时）”两条互不支配方案。
    counts = {(count, round(overrun, 9)) for count, overrun, _ in frontier}
    assert (0, 0.0) in counts and (1, 5.0) in counts


def test_invalid_overtime_cap_fails_closed():
    board = flybar_board([
        ('甲班', ['台口吊杆'], [flybar_gap('A', '2025-12-28T09:00:00+08:00', '2025-12-28T09:30:00+08:00')])])
    with pytest.raises(ValueError, match='加班上限'):
        flybar_solve({}, {}, board, -1)
    with pytest.raises(ValueError, match='加班上限'):
        flybar_solve({}, {}, board, True)

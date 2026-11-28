from datetime import timedelta

from .contracts import flybar_CrewPlacement, flybar_WindowPlacement


def flybar_earliest_fit(gap, busy, minutes):
    """在指定空档内返回不与班组既有检修重叠的最早起点，放不下返回 None。"""
    cursor = gap.start
    for busy_start, busy_end in busy:
        if busy_end <= gap.start:
            continue
        if busy_start >= gap.end:
            break
        if busy_start >= cursor + timedelta(minutes=minutes):
            break
        if busy_end > cursor:
            cursor = busy_end
    end = cursor + timedelta(minutes=minutes)
    if end <= gap.end:
        return cursor, end
    return None


def flybar_gaps_for_crew(crew, minutes):
    gaps = [gap for gap in crew.gaps if gap.minutes >= minutes]
    # 若空档 A 完整包含 B，则任何能放进 B 的安排都能放进 A，B 是冗余候选。
    kept = [gap for gap in gaps
            if not any(other is not gap and other.start <= gap.start and other.end >= gap.end
                       for other in gaps)]
    return tuple(sorted(kept, key=lambda gap: (gap.start, gap.window_id)))


def flybar_crew_frontier(jobs, crew, overtime_cap, tolerance):
    """枚举单个班组的全部可行排法，返回按 (排入单数↑, 预计超时↓) 的 Pareto 前沿。

    jobs 仅含该班组负责分区的单据；busy 只在本班组内积累，因此天然满足
    “同一班组检修时段不得重叠”。每条前沿记录可直接重建的完整排法。
    """
    jobs = sorted(jobs, key=lambda job: (-job['ticket'].plan_minutes, job['reference']))
    frontier = {(0, 0.0): ()}

    def dominates(count, overrun):
        for (c, o) in frontier:
            if c >= count and o <= overrun + tolerance and (c > count or o < overrun - tolerance):
                return True
        return False

    def dfs(index, busy, overrun, layout):
        if index == len(jobs):
            key = (len(layout), round(overrun, 9))
            if not dominates(*key):
                # 剔除被新方案支配的旧方案后登记。
                stale = [k for k in frontier
                         if key[0] >= k[0] and key[1] <= k[1] + tolerance
                         and (key[0] > k[0] or key[1] < k[1] - tolerance)]
                for k in stale:
                    del frontier[k]
                signature = tuple(sorted(layout))
                if key not in frontier or signature < frontier[key]:
                    frontier[key] = signature
            return
        remaining = len(jobs) - index
        best_count = max(c for c, _ in frontier) if frontier else 0
        if len(layout) + remaining < best_count:
            return
        job = jobs[index]
        ticket = job['ticket']
        # 跳过该单据。
        dfs(index + 1, busy, overrun, layout)
        for gap in flybar_gaps_for_crew(crew, ticket.plan_minutes):
            added_overrun = max(0., ticket.point_minutes - gap.minutes)
            if overrun + added_overrun > overtime_cap + tolerance:
                continue
            fit = flybar_earliest_fit(gap, busy, ticket.plan_minutes)
            if fit is None:
                continue
            start, end = fit
            busy.append((start, end))
            busy.sort(key=lambda interval: (interval[0], interval[1]))
            dfs(index + 1, busy, overrun + added_overrun,
                layout + ((ticket.reference, gap.window_id, start, end, added_overrun),))
            busy.remove((start, end))

    dfs(0, [], 0., ())
    return tuple((count, overrun, layout) for (count, overrun), layout in sorted(frontier.items()))


def flybar_combine(crew_options, overtime_cap, tolerance):
    """各班组各选一条前沿方案，在超时上限内最大化总排入单数，确定性打破平局。"""
    best = {'count': -1, 'overrun': float('inf'), 'signature': (), 'pick': None}
    selection = {}

    def walk(index, overrun, count):
        if index == len(crew_options):
            signature = tuple(sorted(selection.items()))
            if (count > best['count'] or
                    (count == best['count'] and overrun < best['overrun'] - tolerance) or
                    (count == best['count'] and abs(overrun - best['overrun']) <= tolerance
                     and signature < best['signature'])):
                best.update(count=count, overrun=overrun, signature=signature, pick=dict(selection))
            return
        crew_name, options = crew_options[index]
        upper = count + sum(max(opt[0] for opt in opts) for _, opts in crew_options[index:])
        if upper < best['count']:
            return
        for opt_count, opt_overrun, layout in options:
            if overrun + opt_overrun > overtime_cap + tolerance:
                continue
            selection[crew_name] = layout
            walk(index + 1, overrun + opt_overrun, count + opt_count)
        selection.pop(crew_name, None)

    walk(0, 0., 0)
    return best['pick'], round(best['overrun'], 9)


def flybar_solve(minutes_map, candidates_by_ref, board, overtime_cap, unavailable=frozenset()):
    """在全班预计超时上限内最大化排入单数（分班组精确枚举 + 全局组合）。

    约束：
      * 单据不可拆分，必须整块落入某一个空档；
      * 同一班组的检修时段不得重叠（即使空档本身重叠）；
      * 占用按保守安全分钟试算，预计超时为均值点估计超出空档长度的部分；
      * 待复核（manual）等被拦截单据不参与排窗，不占任何空档。
    返回 (queue, expected_overrun, crew_minutes)，queue 按 minutes_map 输入顺序排列。
    """
    if not isinstance(overtime_cap, (int, float)) or isinstance(overtime_cap, bool) or overtime_cap < 0:
        raise ValueError('加班上限须为非负数值')
    tolerance = 1e-9
    jobs_by_crew: dict[str, list] = {}
    static_state = {}
    for reference, ticket in minutes_map.items():
        candidate = candidates_by_ref[reference]
        if candidate.reasons:
            static_state[reference] = flybar_CrewPlacement(
                reference, 'manual', 0, None, tuple(candidate.reasons))
            continue
        if candidate.prediction < candidate.cutoff:
            static_state[reference] = flybar_CrewPlacement(
                reference, 'monitor', 0, None, ('BELOW_ACTION_THRESHOLD',))
            continue
        if ticket.area in unavailable:
            static_state[reference] = flybar_CrewPlacement(
                reference, 'held', 0, None, ('AREA_UNAVAILABLE',))
            continue
        owner = next((crew for crew in board.crews if ticket.area in crew.areas), None)
        if owner is None or not flybar_gaps_for_crew(owner, ticket.plan_minutes):
            static_state[reference] = flybar_CrewPlacement(
                reference, 'waiting', 0, None, ('NO_FIT_WINDOW',))
            continue
        jobs_by_crew.setdefault(owner.crew, []).append({'reference': reference, 'ticket': ticket})

    crew_options = []
    for crew in board.crews:
        jobs = jobs_by_crew.get(crew.crew, [])
        options = flybar_crew_frontier(jobs, crew, float(overtime_cap), tolerance) if jobs else ((0, 0., ()),)
        crew_options.append((crew.crew, options))

    pick, total_overrun = flybar_combine(crew_options, float(overtime_cap), tolerance)

    gap_index = {(crew.crew, gap.window_id): gap for crew in board.crews for gap in crew.gaps}
    placements = {}
    crew_minutes: dict[str, int] = {}
    chosen = pick or {}
    for crew_name, layout in chosen.items():
        for reference, window_id, start, end, added_overrun in layout:
            ticket = minutes_map[reference]
            gap = gap_index[(crew_name, window_id)]
            placements[reference] = flybar_CrewPlacement(
                reference, 'scheduled', ticket.plan_minutes,
                flybar_WindowPlacement(reference, crew_name, window_id, start, end,
                                       ticket.plan_minutes, gap.minutes, added_overrun),
                ('WINDOW_RESERVED',))
            crew_minutes[crew_name] = crew_minutes.get(crew_name, 0) + ticket.plan_minutes

    queue = []
    for reference in minutes_map:
        if reference in placements:
            queue.append(placements[reference])
        elif reference in static_state:
            queue.append(static_state[reference])
        else:
            queue.append(flybar_CrewPlacement(reference, 'waiting', 0, None,
                                              ('NO_FIT_WINDOW',)))
    return tuple(queue), total_overrun, crew_minutes

import json
from datetime import datetime
from .contracts import flybar_CrewGap, flybar_CrewRoster, flybar_RehearsalBoard
from ..profile import flybar_AREA_NAMES


def flybar_parse_instant(value, field):
    if not isinstance(value, str):
        raise ValueError(f'{field} 必须是 ISO 时间字符串')
    try:
        instant = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
    except ValueError as error:
        raise ValueError(f'{field} 时间格式错误') from error
    if instant.utcoffset() is None:
        raise ValueError(f'{field} 必须带时区')
    return instant


def flybar_load_board(payload):
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode('utf-8')
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError as error:
            raise ValueError('排练表不是合法 JSON') from error
    if not isinstance(payload, dict):
        raise ValueError('排练表顶层必须是对象')

    revision = payload.get('board_revision')
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise ValueError('排练表版本号必须是正整数')
    issued = flybar_parse_instant(payload.get('board_issued'), 'board_issued')

    raw_crews = payload.get('crews')
    if not isinstance(raw_crews, list) or not raw_crews:
        raise ValueError('排练表至少需要一个班组')

    crews = []
    seen_crews = set()
    seen_windows = set()
    covered_areas = set()
    for raw_crew in raw_crews:
        if not isinstance(raw_crew, dict):
            raise ValueError('班组条目必须是对象')
        crew = str(raw_crew.get('crew', '')).strip()
        if not crew or len(crew) > 48:
            raise ValueError('班组名称缺失或过长')
        if crew in seen_crews:
            raise ValueError(f'班组 {crew} 重复登记')
        seen_crews.add(crew)

        areas = raw_crew.get('areas')
        if not isinstance(areas, list) or not areas:
            raise ValueError(f'班组 {crew} 缺少负责分区')
        if any(area not in flybar_AREA_NAMES for area in areas):
            raise ValueError(f'班组 {crew} 含未知分区')
        if len(set(areas)) != len(areas):
            raise ValueError(f'班组 {crew} 分区重复登记')
        covered_areas.update(areas)

        raw_gaps = raw_crew.get('windows')
        if not isinstance(raw_gaps, list) or not raw_gaps:
            raise ValueError(f'班组 {crew} 至少需要一个空档')
        gaps = []
        for raw_gap in raw_gaps:
            if not isinstance(raw_gap, dict):
                raise ValueError(f'班组 {crew} 的空档必须是对象')
            window_id = str(raw_gap.get('window_id', '')).strip()
            if not window_id or len(window_id) > 48:
                raise ValueError(f'班组 {crew} 空档编号缺失或过长')
            if window_id in seen_windows:
                raise ValueError(f'空档编号 {window_id} 重复')
            seen_windows.add(window_id)
            start = flybar_parse_instant(raw_gap.get('start'), f'{window_id}.start')
            end = flybar_parse_instant(raw_gap.get('end'), f'{window_id}.end')
            if end <= start:
                raise ValueError(f'空档 {window_id} 结束时间必须晚于开始时间')
            gaps.append(flybar_CrewGap(window_id, start, end))
        # 同班组空档允许重叠，仅按开始时间排序便于回放。
        crews.append(flybar_CrewRoster(crew, tuple(areas), tuple(sorted(gaps, key=lambda gap: (gap.start, gap.window_id)))))

    missing = [area for area in flybar_AREA_NAMES if area not in covered_areas]
    if missing:
        raise ValueError(f'排练表未覆盖分区：{"、".join(missing)}')
    return flybar_RehearsalBoard(revision, issued, tuple(crews))

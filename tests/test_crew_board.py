import json
from pathlib import Path

import pytest

from flybarservice.crew_windows import flybar_load_board
from flybarservice.workflow import flybar_DEFAULT_BOARD


def test_sample_board_loads_and_covers_all_areas():
    from flybarservice.profile import flybar_AREA_NAMES
    board = flybar_load_board(Path(flybar_DEFAULT_BOARD).read_text(encoding='utf-8'))
    assert board.board_revision >= 1
    covered = {area for crew in board.crews for area in crew.areas}
    assert covered == set(flybar_AREA_NAMES)
    assert all(gap.end > gap.start for crew in board.crews for gap in crew.gaps)


def test_overlapping_gaps_within_one_crew_are_allowed():
    payload = {
        'board_revision': 1, 'board_issued': '2025-12-27T18:00:00+08:00',
        'crews': [
            {'crew': '甲班', 'areas': ['台口吊杆'], 'windows': [
                {'window_id': 'A', 'start': '2025-12-28T09:00:00+08:00', 'end': '2025-12-28T10:00:00+08:00'},
                {'window_id': 'B', 'start': '2025-12-28T09:30:00+08:00', 'end': '2025-12-28T10:30:00+08:00'}]},
            {'crew': '乙班', 'areas': ['中台吊杆'], 'windows': [
                {'window_id': 'C', 'start': '2025-12-28T09:00:00+08:00', 'end': '2025-12-28T10:00:00+08:00'}]},
            {'crew': '丙班', 'areas': ['后台吊杆'], 'windows': [
                {'window_id': 'D', 'start': '2025-12-28T09:00:00+08:00', 'end': '2025-12-28T10:00:00+08:00'}]},
        ]}
    board = flybar_load_board(json.dumps(payload))
    jia = next(crew for crew in board.crews if crew.crew == '甲班')
    assert jia.gaps[0].minutes == 60 and jia.gaps[1].start < jia.gaps[0].end


def test_parser_rejects_bad_payloads():
    base = {
        'board_revision': 1, 'board_issued': '2025-12-27T18:00:00+08:00',
        'crews': [
            {'crew': '甲班', 'areas': ['台口吊杆'], 'windows': [
                {'window_id': 'A', 'start': '2025-12-28T09:00:00+08:00', 'end': '2025-12-28T10:00:00+08:00'}]},
            {'crew': '乙班', 'areas': ['中台吊杆'], 'windows': [
                {'window_id': 'B', 'start': '2025-12-28T09:00:00+08:00', 'end': '2025-12-28T10:00:00+08:00'}]},
            {'crew': '丙班', 'areas': ['后台吊杆'], 'windows': [
                {'window_id': 'C', 'start': '2025-12-28T09:00:00+08:00', 'end': '2025-12-28T10:00:00+08:00'}]},
        ]}

    def clone():
        return json.loads(json.dumps(base))

    bad_revision = clone()
    bad_revision['board_revision'] = 0
    with pytest.raises(ValueError, match='版本号'):
        flybar_load_board(json.dumps(bad_revision))

    no_timezone = clone()
    no_timezone['crews'][0]['windows'][0]['start'] = '2025-12-28T09:00:00'
    with pytest.raises(ValueError, match='时区'):
        flybar_load_board(json.dumps(no_timezone))

    reversed_gap = clone()
    reversed_gap['crews'][0]['windows'][0]['end'] = '2025-12-28T08:00:00+08:00'
    with pytest.raises(ValueError, match='结束时间'):
        flybar_load_board(json.dumps(reversed_gap))

    duplicate_window = clone()
    duplicate_window['crews'][1]['windows'][0]['window_id'] = 'A'
    with pytest.raises(ValueError, match='空档编号'):
        flybar_load_board(json.dumps(duplicate_window))

    unknown_area = clone()
    unknown_area['crews'][0]['areas'] = ['不存在分区']
    with pytest.raises(ValueError, match='未知分区'):
        flybar_load_board(json.dumps(unknown_area))

    missing_area = clone()
    missing_area['crews'] = missing_area['crews'][:2]
    with pytest.raises(ValueError, match='未覆盖分区'):
        flybar_load_board(json.dumps(missing_area))


def test_parser_rejects_malformed_json_and_types():
    with pytest.raises(ValueError, match='JSON'):
        flybar_load_board('{not json')
    with pytest.raises(ValueError, match='对象'):
        flybar_load_board(json.dumps([]))

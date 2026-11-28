import json
from pathlib import Path

from fastapi.testclient import TestClient

from flybarservice.api import app
from flybarservice.workflow import flybar_DEFAULT_BOARD


def test_crew_endpoints_preview_invariants_and_issue(monkeypatch, tmp_path):
    monkeypatch.setenv('DECISION_LOG', str(tmp_path / 'crew.db'))
    client = TestClient(app)

    board = client.get('/api/crew/board').json()
    assert board['board']['board_revision'] >= 1
    assert board['evidence']['error_profile']['samples'] >= 12

    preview = client.post('/api/crew/preview', json={}).json()['report']
    assert preview['invariants']['healthy']
    assert preview['summary']['total'] == len(preview['queue'])
    assert preview['summary']['expected_overrun'] <= preview['scenario']['overtime_cap'] + 1e-9
    # 每张单据的分钟试算都在文档中可追溯。
    assert set(preview['minutes']) == {item['reference'] for item in preview['queue']}

    payload = {**preview['scenario'], 'fingerprint': preview['fingerprint'],
               'operator': '排窗签发员', 'key': 'crew-window-v1', 'expected_revision': 0}
    issued = client.post('/api/crew/issue', json=payload)
    assert issued.status_code == 201 and issued.json()['revision'] == 1
    # 幂等重放。
    assert client.post('/api/crew/issue', json=payload).status_code == 200


def test_stale_preview_is_rejected_after_board_changes(monkeypatch, tmp_path):
    monkeypatch.setenv('DECISION_LOG', str(tmp_path / 'stale.db'))
    client = TestClient(app)
    preview = client.post('/api/crew/preview', json={}).json()['report']

    # 模拟上游排练表更新：抬高 board_revision 并改动一个空档，旧指纹必须失效。
    original = Path(flybar_DEFAULT_BOARD)
    raw = json.loads(original.read_text(encoding='utf-8'))
    raw['board_revision'] += 1
    raw['crews'][0]['windows'][0]['end'] = '2025-12-28T10:00:00+08:00'
    replacement = tmp_path / 'crew-windows.json'
    replacement.write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setenv('CREW_BOARD', str(replacement))

    payload = {**preview['scenario'], 'fingerprint': preview['fingerprint'],
               'operator': '排窗签发员', 'key': 'stale-key', 'expected_revision': 0}
    response = client.post('/api/crew/issue', json=payload)
    assert response.status_code == 409
    assert '重算' in response.json()['detail']

    fresh = client.post('/api/crew/preview', json={}).json()['report']
    assert fresh['fingerprint'] != preview['fingerprint']
    ok = {**fresh['scenario'], 'fingerprint': fresh['fingerprint'],
          'operator': '排窗签发员', 'key': 'fresh-key', 'expected_revision': 0}
    assert client.post('/api/crew/issue', json=ok).status_code == 201


def test_overtime_cap_validation_and_zero_cap(monkeypatch, tmp_path):
    monkeypatch.setenv('DECISION_LOG', str(tmp_path / 'cap.db'))
    client = TestClient(app)
    assert client.post('/api/crew/preview', json={'overtime_cap': -1}).status_code == 422
    zero = client.post('/api/crew/preview', json={'overtime_cap': 0}).json()['report']
    assert zero['summary']['expected_overrun'] <= 1e-9
    assert zero['invariants']['healthy']


def test_crew_issue_rejects_when_invariants_unhealthy(monkeypatch, tmp_path):
    monkeypatch.setenv('DECISION_LOG', str(tmp_path / 'invariant.db'))
    client = TestClient(app)
    preview = client.post('/api/crew/preview', json={}).json()['report']
    # 指纹被篡改而内容不变时，签发应被拦截（409），不会写入带病回执。
    payload = {**preview['scenario'], 'fingerprint': '0' * 64,
               'operator': '排窗签发员', 'key': 'bad-fingerprint', 'expected_revision': 0}
    assert client.post('/api/crew/issue', json=payload).status_code == 409


def test_malformed_board_returns_422(monkeypatch, tmp_path):
    bad_board = tmp_path / 'bad-crew.json'
    bad_board.write_text('{not valid json', encoding='utf-8')
    monkeypatch.setenv('CREW_BOARD', str(bad_board))
    client = TestClient(app)
    assert client.get('/api/crew/board').status_code == 422
    assert client.post('/api/crew/preview', json={}).status_code == 422


def test_crew_plan_shares_receipt_book_with_legacy_issue(monkeypatch, tmp_path):
    monkeypatch.setenv('DECISION_LOG', str(tmp_path / 'shared.db'))
    client = TestClient(app)
    crew = client.post('/api/crew/preview', json={}).json()['report']
    client.post('/api/crew/issue', json={**crew['scenario'], 'fingerprint': crew['fingerprint'],
                                         'operator': '排窗签发员', 'key': 'crew-only',
                                         'expected_revision': 0})
    history = client.get('/api/issued').json()
    assert history['integrity']['healthy'] and history['integrity']['versions'] == 1
    # 回执内容即试算文档（含其自身预览指纹），与既有容量排窗共用同一账本和链。
    signed = client.get('/api/issued/1').json()
    assert signed['report']['fingerprint'] == crew['fingerprint']
    assert signed['report']['summary'] == crew['summary']

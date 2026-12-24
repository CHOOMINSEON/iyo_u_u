import json

import pytest

from studio import guided, workflow_files
from studio.guided_texts import OLD_TYPE_GUIDELINES, TYPE_GUIDELINES


def test_bundled_workflows_load_without_errors():
    flows, errors = workflow_files.load()
    assert errors == []
    assert {'common', 'product_mukbang'} <= set(flows)
    flow = flows['product_mukbang']
    assert flow['number'] == 2 and flow['name'] == guided.STYLES['product_mukbang']['name']
    titles = [s['title'] for s in flow['steps']]
    assert titles[0] == '기획 콘티부터 확인' and '먹방 리듬' in titles and '무음 0' in titles
    assert all(s['do'] for s in flow['steps']) and len(flow['checklist']) >= 10
    # 붕어빵 3종에서 정한 규칙이 들어 있다
    text = json.dumps(flow, ensure_ascii=False)
    for phrase in ['오뚜기 → 2. 비비고 → 3. 밀클레버', '천천히 찢는', '베어 물고', 'AI 목소리', '0.15초', '최종 속도']:
        assert phrase in text


def test_settings_override_styles_and_keep_auto_edit_same():
    assert guided.STYLES['product_mukbang']['target'] == (45, 60)
    new = guided.parse_guideline(TYPE_GUIDELINES['product_mukbang'], 'product_mukbang')
    old = guided.parse_guideline(OLD_TYPE_GUIDELINES['product_mukbang_2026_12_19'], 'product_mukbang')
    mid = guided.parse_guideline(OLD_TYPE_GUIDELINES['product_mukbang_2026_12_22'], 'product_mukbang')
    for key in ['target', 'playback', 'hook', 'order', 'group_products', 'fast', 'no_silence', 'face_talk', 'bites']:
        assert new[key] == old[key] == mid[key], key
    # 붕어빵 3종 규칙은 자동 편집을 바꾸지 않았다. 귀멸의칼날 5종 최종본 규칙은 바꾼다(뜯는 장면 빼기 · 맛 평가 소리 아래 먹는 컷).
    assert mid['keep'] == old['keep'] and new['keep'] == old['keep'] - {'opening'}
    assert mid['overlay_eating'] and new['bite_bed'] and not new['overlay_eating'] and not new['talk_on_own_shot'] and not new['whole_bite']
    assert '천천히 찢는' in TYPE_GUIDELINES['product_mukbang']
    for key in ['product_mukbang_2026_12_19', 'product_mukbang_2026_12_22', 'product_mukbang_2026_12_23']:
        assert guided.is_default_text(OLD_TYPE_GUIDELINES[key])


def test_bad_files_are_skipped(tmp_path):
    (tmp_path / 'good.json').write_text(json.dumps({'format': 'iyoring-workflow', 'version': 1, 'style': 'x',
        'settings': {'target': [10, 20]}, 'steps': [{'title': 'a', 'do': ['b']}], 'checklist': ['c']}), encoding='utf-8')
    (tmp_path / 'broken.json').write_text('{', encoding='utf-8')
    (tmp_path / 'wrong.json').write_text(json.dumps({'format': 'other', 'version': 1, 'style': 'y'}), encoding='utf-8')
    (tmp_path / 'badkey.json').write_text(json.dumps({'format': 'iyoring-workflow', 'version': 1, 'style': 'z', 'settings': {'speed': 2}}), encoding='utf-8')
    flows, errors = workflow_files.load(tmp_path)
    assert list(flows) == ['x'] and len(errors) == 3
    styles = {'x': {'target': (1, 2), 'name': 'X'}}
    workflow_files.apply_settings(styles, flows)
    assert styles['x']['target'] == (10, 20)


def test_missing_folder_is_fine(tmp_path):
    assert workflow_files.load(tmp_path / 'none') == ({}, [])


def test_defaults_api_sends_workflow(owner):
    body = owner.get("/api/guided/defaults").json()
    pm = next(s for s in body['styles'] if s['key'] == 'product_mukbang')
    assert pm['workflow']['steps'] and body['common_workflow']['style'] == 'common'
    assert body['workflow_errors'] == []
    assert next(s for s in body['styles'] if s['key'] == 'oneshot')['workflow'] is None


def test_event_flow_is_type_eight():
    flow = workflow_files.load()[0]['event']
    assert flow['number'] == 8 == list(guided.STYLES).index('event') + 1
    assert flow['name'] == guided.STYLES['event']['name'] and flow['steps'] and flow['checklist']
    assert guided.STYLES['event']['target'] == (18, 25) and guided.STYLES['vlog']['target'] == (60, 70)


def test_merged_document_matches_program_files():
    """docs의 통합 워크플로우 JSON과 프로그램이 읽는 파일이 똑같다."""
    path = workflow_files.FOLDER.parent.parent / 'docs' / '통합_워크플로우' / '이요링_통합_워크플로우.json'
    merged = json.loads(path.read_text(encoding='utf-8'))
    files = {f.stem: json.loads(f.read_text(encoding='utf-8')) for f in workflow_files.FOLDER.glob('*.json')}
    assert merged['workflows'] == files
    assert [(t['number'], t['style']) for t in merged['video_types']] == list(enumerate(guided.STYLES, 1))
    assert next(t for t in merged['video_types'] if t['style'] == 'event')['guideline_prompt'] == guided.GUIDELINES['event']

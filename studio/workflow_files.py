"""영상 유형별 작업 순서(워크플로우) JSON 읽기.

studio/workflows/<유형 키>.json 하나가 영상 유형 하나의 작업 순서·체크리스트·기본 설정이다.
common.json은 모든 유형에 붙는 채널 공통 규칙. 사람이 읽는 같은 내용은 docs/워크플로우_*.md에 있다.

- settings: 자동 편집 유형 값(guided.STYLES)의 시작값을 이 파일로 덮어쓴다(목표 길이·구성 순서 등).
- steps·checklist·numbers: 편집 지침 탭에 '작업 순서'로 보여 준다.
파일이 없거나 형식이 틀리면 그 파일만 건너뛰고 프로그램은 원래 값으로 동작한다.
"""
import json
from pathlib import Path

FOLDER = Path(__file__).with_name('workflows')
FORMAT = 'iyoring-workflow'
SETTING_KEYS = {'target', 'hook', 'narration', 'max_silent_visual', 'max_shot', 'frame', 'order', 'note', 'name'}


def _text_list(value, name, where):
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ValueError(f'{where}: {name}는 글자 목록이어야 해요.')
    return [v.strip() for v in value]


def validate(data, where='workflow'):
    """형식을 확인하고 화면에 보낼 모양으로 정리한다. 틀리면 ValueError."""
    if not isinstance(data, dict) or data.get('format') != FORMAT or data.get('version') != 1:
        raise ValueError(f'{where}: format은 "{FORMAT}", version은 1이어야 해요.')
    style = data.get('style')
    if not isinstance(style, str) or not style:
        raise ValueError(f'{where}: style(유형 키)이 없어요.')
    steps = []
    for i, step in enumerate(data.get('steps') or []):
        if not isinstance(step, dict) or not isinstance(step.get('title'), str) or not step['title'].strip():
            raise ValueError(f'{where}: steps[{i}]에 title이 없어요.')
        steps.append({'id': str(step.get('id') or i), 'title': step['title'].strip(),
                      'do': _text_list(step.get('do') or [], f'steps[{i}].do', where)})
    settings = data.get('settings') or {}
    if not isinstance(settings, dict) or set(settings) - SETTING_KEYS:
        raise ValueError(f'{where}: settings에는 {sorted(SETTING_KEYS)}만 쓸 수 있어요.')
    if 'target' in settings:
        t = settings['target']
        if not (isinstance(t, list) and len(t) == 2 and all(isinstance(x, (int, float)) for x in t) and 0 < t[0] < t[1] <= 600):
            raise ValueError(f'{where}: settings.target은 [최소초, 최대초]여야 해요.')
    numbers = data.get('numbers') or {}
    if not isinstance(numbers, dict):
        raise ValueError(f'{where}: numbers는 이름: 값 모음이어야 해요.')
    return {'style': style, 'number': data.get('number'), 'name': str(data.get('name') or style),
            'summary': str(data.get('summary') or ''), 'learned_from': data.get('learned_from') or [],
            'settings': settings, 'numbers': numbers, 'steps': steps,
            'checklist': _text_list(data.get('checklist') or [], 'checklist', where)}


def load(folder=FOLDER):
    """유형 키 → 정리된 워크플로우. 틀린 파일은 errors에 남기고 건너뛴다."""
    found, errors = {}, []
    for path in sorted(Path(folder).glob('*.json')) if Path(folder).is_dir() else []:
        try:
            item = validate(json.loads(path.read_text(encoding='utf-8')), path.name)
        except (OSError, ValueError) as error:
            errors.append(str(error))
            continue
        found[item['style']] = item
    return found, errors


def apply_settings(styles, workflows):
    """워크플로우 settings로 유형 기본값을 덮어쓴다(없는 유형은 건드리지 않음)."""
    for key, flow in workflows.items():
        if key in styles:
            for name, value in flow['settings'].items():
                styles[key][name] = tuple(value) if name == 'target' else value
    return styles

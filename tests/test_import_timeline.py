import pytest

from studio import timeline

ASSETS = {'a1': {'status': 'ready', 'metadata': {'duration': 60, 'has_video': True}},
          'a2': {'status': 'ready', 'metadata': {'duration': 30, 'has_video': True}}}


def body(**extra):
    return {'format': 'iyoring-timeline', 'version': 1, 'name': '붕어빵', 'speed': 1.3,
            'files': [{'key': 'B', 'path': 'D:/원본/b.mp4'}, {'key': 'O', 'path': 'D:/원본/o.mp4'}],
            'clips': [{'file': 'B', 'start': 1, 'end': 3, 'label': '대사'}, {'file': 'O', 'start': 0, 'end': 2}],
            'layers': [{'file': 'O', 'start': 5, 'end': 6, 'at': 0.5, 'track': 1, 'speed': .5, 'mute': True}], **extra}


def test_import_is_parsed_and_built_into_a_timeline():
    plan = timeline.parse_import(body())
    pending = {'assets': {'B': 'a1', 'O': 'a2'}, 'clips': plan['clips'], 'layers': plan['layers']}
    state = timeline.build_import(pending, {'fps': 30, 'pending_import': pending}, ASSETS)
    assert [c['asset_id'] for c in state['clips']] == ['a1', 'a2'] and 'pending_import' not in state
    layer = state['layers'][0]
    assert layer['asset_id'] == 'a2' and layer['speed'] == .5 and layer['mute'] is True
    assert timeline.layer_length(layer) == pytest.approx(2)


@pytest.mark.parametrize('bad', [{'format': 'x'}, {'clips': []}, {'clips': [{'file': 'Z', 'start': 0, 'end': 1}]},
                                 {'speed': 3}, {'files': [{'key': 'B', 'path': 'a'}, {'key': 'B', 'path': 'b'}]}])
def test_bad_imports_are_rejected(bad):
    with pytest.raises(ValueError):
        timeline.parse_import(body(**bad))

import pytest

from studio import timeline

ASSETS = {'v': {'status': 'ready', 'metadata': {'duration': 10, 'has_video': True}},
          'm': {'status': 'ready', 'metadata': {'duration': 5, 'has_video': False}}}


def state(**layer):
    base = {'id': 'l1', 'track': 1, 'asset_id': 'v', 'start': 1, 'end': 4, 'at': 2}
    return {'clips': [{'id': 'c', 'asset_id': 'v', 'start': 0, 'end': 10}], 'layers': [{**base, **layer}]}


def test_valid_layers_are_cut_on_hundredths():
    # 원본 구간(start·end)은 0.01초 단위(싱크 맞추기), 프레임 경계 값은 그대로, 놓는 위치(at)는 반올림하지 않는다
    s = timeline.validate_state(state(at=2.0101, start=1.0123), ASSETS)
    assert s['layers'][0]['start'] == pytest.approx(1.01)
    assert timeline.validate_state(state(start=3.266666666, end=5), ASSETS)['layers'][0]['start'] == pytest.approx(98 / 30)
    assert s['layers'][0]['at'] == pytest.approx(2.0101)


@pytest.mark.parametrize('bad', [{'track': 0}, {'track': 6}, {'end': 11}, {'at': -1}, {'asset_id': 'x'}, {'volume': 41}])
def test_invalid_layers_are_rejected(bad):
    with pytest.raises(ValueError):
        timeline.validate_state(state(**bad), ASSETS)


def test_layers_in_group_range_are_shifted_and_trimmed():
    s = {'layers': [{'id': 'a', 'track': 2, 'asset_id': 'm', 'start': 0, 'end': 5, 'at': 3},
                    {'id': 'b', 'track': 1, 'asset_id': 'v', 'start': 1, 'end': 4, 'at': 20}]}
    out = timeline.layers_in(s, 4, 10)
    assert len(out) == 1 and out[0]['at'] == 0 and out[0]['start'] == 1 and out[0]['end'] == 5


def test_render_signature_changes_with_layers():
    a = {'clips': [], 'layers': []}
    b = {'clips': [], 'layers': [{'id': 'x'}]}
    assert timeline.render_signature(a) != timeline.render_signature(b)


def test_layer_speed_is_validated_and_stretches_length():
    s = timeline.validate_state(state(speed=.5), ASSETS)
    assert timeline.layer_length(s['layers'][0]) == pytest.approx(6)     # 원본 3초 ÷ 0.5배 = 6초
    for bad in [.1, 5, 'x']:
        with pytest.raises(ValueError):
            timeline.validate_state(state(speed=bad), ASSETS)


def test_slow_layer_is_trimmed_in_source_time():
    s = {'layers': [{'id': 'a', 'track': 1, 'asset_id': 'v', 'start': 1, 'end': 4, 'at': 2, 'speed': .5}]}
    out = timeline.layers_in(s, 4, 6)          # 편집본 2~8초에 걸린 슬로우 레이어의 4~6초 부분
    assert out[0]['at'] == 0 and out[0]['start'] == pytest.approx(2) and out[0]['end'] == pytest.approx(3)


def test_atempo_chain_splits_slow_speeds():
    from studio.media import atempo_chain
    assert atempo_chain(.25) == 'atempo=0.5,atempo=0.500000'


def test_audio_extract_fields_are_validated():
    s = state(audio_only=True)
    s['clips'][0]['mute'] = True
    out = timeline.validate_state(s, ASSETS)
    assert out['clips'][0]['mute'] is True and out['layers'][0]['audio_only'] is True
    with pytest.raises(ValueError):
        timeline.validate_state(state(audio_only=True, mute=True), ASSETS)
    bad = state()
    bad['clips'][0]['mute'] = 'yes'
    with pytest.raises(ValueError):
        timeline.validate_state(bad, ASSETS)


def test_main_clip_speed_changes_length_and_is_validated():
    s = state()
    s['clips'][0]['speed'] = .5
    out = timeline.validate_state(s, ASSETS)
    c = out['clips'][0]
    assert timeline.clip_length(c) == pytest.approx((c['end'] - c['start']) * 2)
    assert timeline.duration(out['clips']) == pytest.approx(sum(timeline.clip_length(x) for x in out['clips']))
    s['clips'][0]['speed'] = 9
    with pytest.raises(ValueError):
        timeline.validate_state(s, ASSETS)


def test_main_clip_volume_is_validated():
    s = state()
    s['clips'][0]['volume'] = 1.5
    assert timeline.validate_state(s, ASSETS)['clips'][0]['volume'] == 1.5
    s['clips'][0]['volume'] = 12.5   # 작게 녹음된 소리는 크게 키울 수 있다
    assert timeline.validate_state(s, ASSETS)['clips'][0]['volume'] == 12.5
    s['clips'][0]['volume'] = 41
    with pytest.raises(ValueError):
        timeline.validate_state(s, ASSETS)


def test_denoise_flag_is_validated():
    s = state(denoise=True)
    s['clips'][0]['denoise'] = True
    out = timeline.validate_state(s, ASSETS)
    assert out['clips'][0]['denoise'] and out['layers'][0]['denoise']
    s['clips'][0]['denoise'] = 'yes'
    with pytest.raises(ValueError):
        timeline.validate_state(s, ASSETS)

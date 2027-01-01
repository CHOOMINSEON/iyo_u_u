import shutil
import subprocess

import numpy as np
import pytest

from studio import media, timeline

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


# ---- 소리 줄 조각의 앞뒤 '틱' 소리: 사인파를 파형 한가운데서 잘라 실제로 합성해서 잰다 ----
RATE, TONE, LEVEL = 48000, 220, .5
SLOPE = 2 * np.pi * TONE / RATE * LEVEL      # 사인파 자체의 샘플 사이 최대 변화(약 0.014). 이보다 훨씬 크면 튀는 소리


def ffmpeg(*args):
    return subprocess.run(['ffmpeg', '-v', 'error', '-y', *map(str, args)], check=True, capture_output=True).stdout


@pytest.fixture(scope='module')
def mixer(tmp_path_factory):
    """소리 없는 4초 편집본 위에 사인파 레이어를 얹어 나온 소리(모노)를 돌려준다."""
    work = tmp_path_factory.mktemp('layers')
    tone, base = work / 'tone.wav', work / 'base.mp4'
    ffmpeg('-f', 'lavfi', '-i', f"aevalsrc='{LEVEL}*sin(2*PI*{TONE}*t)':s={RATE}:d=6", '-c:a', 'pcm_f32le', tone)
    ffmpeg('-f', 'lavfi', '-i', 'color=black:s=90x160:r=30:d=4', '-f', 'lavfi', '-i', f'anullsrc=r={RATE}:cl=stereo', '-t', 4,
           '-c:v', 'libx264', '-c:a', 'pcm_f32le', '-f', 'mov', base)
    meta = media.probe(tone, allow_audio=True)

    def mix(*layers, fps=30):
        out = work / 'out.mp4'
        shutil.copy(base, out)
        media.compose_layers(out, [{'source': tone, 'metadata': meta, 'track': 1, 'audio_only': True, **l} for l in layers],
                             work / 'run', fps, 'standard', True, lossless=True)
        return np.frombuffer(ffmpeg('-i', out, '-map', '0:a:0', '-ac', 1, '-f', 'f32le', '-'), dtype='<f4')
    return mix


def quietest(x, start, end):   # 2.5ms씩 본 소리 크기 중 가장 작은 값
    part = x[round(start * RATE):round(end * RATE)]
    return float(np.sqrt(np.convolve(part ** 2, np.ones(120) / 120, 'valid').min()))


@pytest.mark.parametrize('denoise', [False, True])
@pytest.mark.parametrize('speed', [1, .56, 1.15, 1.3])
def test_layer_sound_opens_and_closes_without_a_click(mixer, speed, denoise):
    start, end, at = 1.01, 1.63, .5                       # 시작·끝 모두 파형이 0이 아닌 자리(크기 0.48, 0.29)
    x = mixer({'start': start, 'end': end, 'at': at, 'speed': speed, 'denoise': denoise})
    assert len(x) == 4 * RATE                             # 전체 길이 그대로
    assert np.abs(np.diff(x)).max() < SLOPE * 1.5         # 페이드가 없으면 0.3~0.5씩 튄다
    heard = np.flatnonzero(np.abs(x) > .01) / RATE
    assert abs(heard[-1] - (at + (end - start) / speed)) < .002     # 끝 자리 그대로(느린 배속에서도 뒤가 잘리지 않는다)
    assert abs(heard[0] - at - denoise * media.DENOISE_LAG) < .002  # 놓은 자리 그대로(노이즈 제거는 원래 0.025초 늦게 나온다)
    middle = x[round((at + .1) * RATE):round((at + .35) * RATE)]
    assert np.abs(middle).max() == pytest.approx(LEVEL, rel=.03)    # 크기 그대로


def test_layer_sound_between_the_fades_is_untouched(mixer):
    x = mixer({'start': 1.01, 'end': 1.63, 'at': .5})
    t = np.arange(round(.51 * RATE), round(1.11 * RATE))  # 앞뒤 0.01초를 뺀 가운데는 원본과 샘플까지 같다(싱크·크기)
    assert np.abs(x[t] - LEVEL * np.sin(2 * np.pi * TONE * (t / RATE + .51))).max() < 1e-4


def test_touching_pieces_of_one_recording_do_not_dip_at_the_seam(mixer):
    whole = mixer({'start': 1.01, 'end': 2.2, 'at': .5})
    split = mixer({'start': 1.63, 'end': 2.2, 'at': 1.12}, {'start': 1.01, 'end': 1.63, 'at': .5})   # 줄에 놓인 순서와 상관없이
    assert np.abs(whole - split).max() < 1e-4             # 나누기만 한 소리는 나누지 않은 소리와 같다


@pytest.mark.parametrize('change', [{'speed': 1.15}, {'speed': .56}, {'volume': .6}, {'denoise': True}])
def test_seam_stays_level_with_speed_volume_or_denoise(mixer, change):
    first = {'start': 1.01, 'end': 1.63, 'at': .5, **{k: v for k, v in change.items() if k != 'volume'}}
    seam = first['at'] + .62 / first.get('speed', 1)
    x = mixer(first, {'start': 1.63, 'end': 2.2, 'at': round(seam, 5), **change})
    assert np.abs(np.diff(x[:round((seam + .1) * RATE)])).max() < SLOPE * 1.5
    assert quietest(x, seam - .01, seam + .035) > .5 * quietest(x, seam + .04, seam + .07)   # 단순 페이드면 거의 0까지 꺼진다


def test_pieces_that_do_not_continue_each_other_both_close(mixer):
    gap = mixer({'start': 1.01, 'end': 1.63, 'at': .5}, {'start': 1.63, 'end': 2.2, 'at': 1.2})       # 편집본에서 떨어져 있음
    assert np.abs(gap[round(1.1201 * RATE):round(1.1999 * RATE)]).max() < 1e-6                       # 끝을 넘어서 들리지 않는다
    other = mixer({'start': 1.01, 'end': 1.63, 'at': .5}, {'start': 3.01, 'end': 3.5, 'at': 1.12})    # 원본의 다른 자리
    assert np.abs(np.diff(other)).max() < SLOPE * 1.5


def test_hundreds_of_pieces_still_export(mixer):
    """윈도우 명령줄 한도(32,767자)를 넘지 않게 긴 필터는 파일로 넘긴다. 나누기만 한 200조각은 통째와 같다."""
    whole = mixer({'start': 1, 'end': 4.2, 'at': .5})
    split = mixer(*[{'id': f's{i}', 'start': round(1 + i * .016, 3), 'end': round(1.016 + i * .016, 3), 'at': round(.5 + i * .016, 3)} for i in range(200)], fps=90)
    assert np.abs(whole - split).max() < 1e-3


def test_fade_shrinks_for_tiny_pieces():
    assert media.layer_fades(1) == 'afade=in:st=0.0000:d=0.0050,afade=out:st=0.9950:d=0.0050'
    assert media.layer_fades(.006) == 'afade=in:st=0.0000:d=0.0030,afade=out:st=0.0030:d=0.0030'
    assert media.layer_fades(1, .025, 1.025) == 'afade=in:st=0.0250:d=0.0050,afade=out:st=1.0250:d=0.0050'


@pytest.mark.parametrize('speed', [1, 1.3])
def test_picture_of_a_layer_with_sound_is_not_longer(tmp_path, speed):
    """소리는 페이드 때문에 원본을 조금 더 읽는다. 화면까지 길어지거나 짧아지면 안 된다(폰처럼 30.106fps 원본)."""
    source, base, out = tmp_path / 'v.mp4', tmp_path / 'base.mp4', tmp_path / 'out.mp4'
    ffmpeg('-f', 'lavfi', '-i', 'testsrc2=s=90x160:r=30.106:d=5', '-f', 'lavfi', '-i', 'sine=d=5', '-c:v', 'libx264', '-c:a', 'aac', source)
    ffmpeg('-f', 'lavfi', '-i', 'color=black:s=360x640:r=30:d=3', '-f', 'lavfi', '-i', 'anullsrc', '-t', 3,
           '-c:v', 'libx264', '-c:a', 'pcm_f32le', '-f', 'mov', base)
    frames = []
    for mute in [False, True]:                            # 소리를 끈 레이어는 더 읽지 않으므로 기준이 된다
        shutil.copy(base, out)
        media.compose_layers(out, [{'source': source, 'metadata': media.probe(source), 'track': 1, 'start': 98 / 30, 'end': 140 / 30,
                                    'at': .5333, 'speed': speed, 'mute': mute}], tmp_path / 'run', 30, 'standard', True, lossless=True)
        frames.append(ffmpeg('-i', out, '-map', '0:v:0', '-f', 'framemd5', '-'))
    assert frames[0] == frames[1]

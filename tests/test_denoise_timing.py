"""노이즈 제거를 켠 소리가 끈 소리와 같은 자리에서 시작해 같은 자리에서 끝나는지 실제로 만들어서 잰다.

afftdn은 소리를 0.025초(48k에서 1200샘플) 늦게 내보내고 끝을 그만큼 버린다. 보정하지 않으면 입모양보다 말이 늦고 끝소리가 잘린다.
"""
import shutil
import subprocess

import numpy as np
import pytest

from studio import media, worker
from studio.settings import DATA
from tests.test_app import upload_video, wait_job

RATE = 48000
# 말소리 흉내: 높낮이가 흔들리는 배음 + 음절처럼 켜졌다 꺼짐 + 바닥 잡음. 반복되지 않아서 시간 차이를 하나로 잴 수 있다.
PITCH = '(180*t+6*sin(2*PI*0.7*t)+2*sin(2*PI*1.9*t))'
VOICE = f'(0.3*sin(2*PI*{PITCH})+0.2*sin(2*PI*3*{PITCH})+0.1*sin(2*PI*7*{PITCH}))*(0.6+0.4*sin(2*PI*4.3*t))+0.004*(random(0)-0.5)'
SECONDS = 4


def ffmpeg(*args):
    return subprocess.run(['ffmpeg', '-v', 'error', '-y', *map(str, args)], check=True, capture_output=True).stdout


def sound(path):   # 첫 소리 줄을 모노로
    return np.frombuffer(ffmpeg('-i', path, '-map', '0:a:0', '-ac', 1, '-ar', RATE, '-f', 'f32le', '-'), dtype='<f4')


def lateness(reference, x, most=.1):
    """x가 reference보다 몇 초 늦은지(상호상관이 가장 큰 자리)."""
    n = 2 ** int(np.ceil(np.log2(len(reference) + len(x))))
    match = np.fft.irfft(np.fft.rfft(x, n) * np.conj(np.fft.rfft(reference, n)), n)
    shift = np.arange(-round(most * RATE), round(most * RATE) + 1)
    return shift[np.argmax(match[shift])] / RATE


def loud(x):
    return float(np.sqrt(np.mean(np.square(x))))


@pytest.fixture(scope='module')
def talk(tmp_path_factory):
    path = tmp_path_factory.mktemp('denoise') / 'talk.mov'
    ffmpeg('-f', 'lavfi', '-i', f'color=black:s=90x160:r=30:d={SECONDS}', '-f', 'lavfi', '-i', f"aevalsrc='{VOICE}':s={RATE}:d={SECONDS}",
           '-c:v', 'libx264', '-c:a', 'pcm_f32le', path)
    return path


@pytest.fixture(scope='module', params=['clip', 'layer'])
def cut(request, talk, tmp_path_factory):
    """원본의 start~end를 기본 줄 컷 또는 소리 줄 조각으로 만들어, 그 자리에서 나온 소리와 그 뒤에 남은 소리를 돌려준다."""
    work, meta = tmp_path_factory.mktemp(request.param), media.probe(talk)

    def clip(start, end, speed=1, denoise=False):
        raw, length = work / 'clip.pcm', (end - start) / speed
        media.render_piece(talk, {'start': start, 'end': end, 'speed': speed, 'denoise': denoise}, meta, work / 'clip.mp4', work / 'run', 30,
                           'standard', True, lambda: False, lambda _: None, audio_raw=raw, frames=round(length * 30))
        return np.fromfile(raw, dtype='<f4').reshape(-1, 2).mean(1), np.zeros(0)

    def layer(start, end, speed=1, denoise=False):
        out, at, length = work / 'layer.mp4', .5, (end - start) / speed
        ffmpeg('-f', 'lavfi', '-i', 'color=black:s=90x160:r=30:d=8', '-f', 'lavfi', '-i', f'anullsrc=r={RATE}:cl=stereo', '-t', 8,
               '-c:v', 'libx264', '-c:a', 'pcm_f32le', '-f', 'mov', out)
        media.compose_layers(out, [{'source': talk, 'metadata': meta, 'track': 1, 'audio_only': True, 'start': start, 'end': end, 'at': at,
                                    'speed': speed, 'denoise': denoise}], work / 'run', 30, 'standard', True, lossless=True)
        x = sound(out)
        assert len(x) == 8 * RATE and not x[:round(at * RATE)].any()
        return x[round(at * RATE):round((at + length) * RATE)], x[round((at + length) * RATE):]
    return {'clip': clip, 'layer': layer}[request.param]


@pytest.mark.parametrize('speed', [1, .56, 1.3])
def test_denoised_sound_keeps_its_place_and_length(cut, speed):
    start, end = 1.01, 2.63                                       # 시작도 끝도 소리 한가운데
    (plain, _), (clean, after) = cut(start, end, speed), cut(start, end, speed, denoise=True)
    assert len(clean) == len(plain) == pytest.approx((end - start) / speed * RATE, abs=2)
    assert abs(lateness(plain, clean)) < .001                     # 보정 전에는 0.025초 늦었다
    edge = round(.02 * RATE)                                      # 페이드(0.005초)를 뺀 맨 앞과 맨 끝에도 소리가 그대로 있다
    skip = round(.005 * RATE)
    assert loud(clean[skip:skip + edge]) > .8 * loud(plain[skip:skip + edge])
    assert loud(clean[-skip - edge:-skip]) > .8 * loud(plain[-skip - edge:-skip])
    assert not after[5:].any()                                    # 놓은 길이를 넘어서 들리지 않는다(5샘플은 시각 반올림 몫)


def test_end_of_the_recording_is_not_lost(cut):
    """원본 맨 끝까지 쓰는 조각은 뒤에 더 읽을 소리가 없다. 그래도 마지막 0.025초가 남아 있어야 한다."""
    (plain, _), (clean, _) = cut(2.5, SECONDS), cut(2.5, SECONDS, denoise=True)
    last = slice(-round(.03 * RATE), -round(.006 * RATE))
    assert len(clean) == len(plain)
    assert loud(clean[last]) > .8 * loud(plain[last])


@pytest.mark.parametrize('speed', [1, 1.3])
def test_denoised_sound_opens_and_closes_without_a_click(cut, speed):
    (plain, _), (clean, _) = cut(1.01, 2.63, speed), cut(1.01, 2.63, speed, denoise=True)
    assert abs(clean[0]) < 1e-4 and abs(clean[-1]) < .01          # 0에서 열리고 0으로 닫힌다
    assert np.abs(np.diff(clean)).max() < 1.1 * np.abs(np.diff(plain)).max()


def test_denoised_cuts_join_like_plain_cuts(talk, tmp_path):
    """나누기만 하고 이어 둔 기본 줄 컷: 노이즈 제거를 켜도 이음새가 끈 것과 같은 자리에서 같은 만큼만 여닫힌다."""
    meta, edges, joined = media.probe(talk), [1.01, 1.63, 2.21, 3.02], {}
    lengths = np.diff(edges).tolist()
    for denoise in [False, True]:
        pieces = []
        for i, (start, end) in enumerate(zip(edges, edges[1:])):
            pieces.append(tmp_path / f'{denoise}{i}.mp4')
            media.render_piece(talk, {'start': start, 'end': end, 'denoise': denoise}, meta, pieces[-1], tmp_path / 'run', 30, 'standard', True,
                               lambda: False, lambda _: None, audio_raw=pieces[-1].with_suffix('.pcm'), frames=round((end - start) * 30))
        joined[denoise] = np.fromfile(worker.join_piece_audio(pieces, lengths, tmp_path, lambda: False), dtype='<f4').reshape(-1, 2).mean(1)
    plain, clean = joined[False], joined[True]
    assert len(clean) == len(plain)
    assert abs(lateness(plain, clean)) < .001
    assert np.abs(np.diff(clean)).max() < 1.1 * np.abs(np.diff(plain)).max()
    for seam in np.cumsum(lengths)[:-1]:                          # 보정 전에는 이음새마다 0.025초씩 소리가 비었다
        near = slice(round((seam - .03) * RATE), round((seam + .03) * RATE))
        assert loud(clean[near]) > .8 * loud(plain[near])


def test_denoised_layer_pieces_join_like_one_piece(talk, tmp_path):
    """나누기만 하고 붙여 둔 소리 줄 조각: 노이즈 제거를 켠 채 나눠도 이음새가 꺼지거나 튀지 않는다."""
    meta, base, out = media.probe(talk), tmp_path / 'base.mp4', tmp_path / 'out.mp4'
    ffmpeg('-f', 'lavfi', '-i', 'color=black:s=90x160:r=30:d=4', '-f', 'lavfi', '-i', f'anullsrc=r={RATE}:cl=stereo', '-t', 4,
           '-c:v', 'libx264', '-c:a', 'pcm_f32le', '-f', 'mov', base)

    def mix(*edges):
        shutil.copy(base, out)
        media.compose_layers(out, [{'source': talk, 'metadata': meta, 'track': 1, 'audio_only': True, 'denoise': True, 'start': a, 'end': b,
                                    'at': round(a - .5, 3)} for a, b in zip(edges, edges[1:])], tmp_path / 'run', 30, 'standard', True, lossless=True)
        return sound(out)
    whole, split = mix(1.01, 3.02), mix(1.01, 1.63, 2.21, 3.02)
    assert len(split) == len(whole)
    assert np.abs(np.diff(split)).max() < 1.1 * np.abs(np.diff(whole)).max()
    for seam in [1.13, 1.71]:
        near = slice(round((seam - .005) * RATE), round((seam + .01) * RATE))
        assert loud(split[near]) > .8 * loud(whole[near])


def test_finished_video_is_the_same_with_denoise_on_or_off(owner, talk, tmp_path):
    """앱에서 내보낸 완성본(기본 줄 컷 + 소리 줄 조각)도 노이즈 제거를 켠 것과 끈 것이 같은 길이, 같은 자리다."""
    source = tmp_path / 'talk.mp4'
    ffmpeg('-i', talk, '-c:v', 'copy', '-c:a', 'aac', '-b:a', '256k', source)
    p, _ = upload_video(owner, source)
    state, first, endpoint, revision, made = p['state'], p['state']['clips'][0], '/api/projects/' + p['id'], p['revision'], []
    for denoise in [False, True]:
        mark = {'denoise': True} if denoise else {}
        state['clips'] = [{**first, 'id': 'a', 'start': .3, 'end': 1.41, **mark}, {**first, 'id': 'b', 'start': 1.41, 'end': 2.2, **mark},
                          {**first, 'id': 'c', 'start': 2.2, 'end': 3.2, 'mute': True}]
        state['layers'] = [{'id': 'l', 'asset_id': first['asset_id'], 'start': 2.4, 'end': 3.27, 'at': 1.95, 'track': 1, 'audio_only': True, **mark}]
        saved = owner.put(endpoint, json={'name': p['name'], 'revision': revision, 'state': state})
        assert saved.status_code == 200, saved.text
        revision = saved.json()['revision']
        job = wait_job(owner, owner.post(endpoint + '/render', json={'revision': revision, 'preview': False}).json()['job_id'])
        assert job['status'] == 'completed', job['message']
        made.append(sound(DATA / 'exports' / job['id'] / next(f['name'] for f in job['result']['files'] if f['type'] == 'video')))
    plain, clean = made
    assert len(clean) == len(plain)
    for part in [slice(0, round(1.85 * RATE)), slice(round(1.95 * RATE), round(2.82 * RATE))]:   # 기본 줄 컷만 들리는 곳, 소리 줄 조각만 들리는 곳
        assert abs(lateness(plain[part], clean[part])) < .001

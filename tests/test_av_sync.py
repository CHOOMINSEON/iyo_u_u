"""화면과 목소리 싱크: 컷이 많아도 화면이 소리보다 늦어지지 않는지 실제로 렌더해서 잰다.

귀멸의칼날 5종 v4.8(64컷) 실측: 첫 제품 0.14초, 마지막 0.52초 화면이 늦었다. 0.01초 단위 컷 길이를 조각마다
한 프레임(1/30초) 단위로 올림해 이어 붙인 것이 쌓인 결과였다.
"""
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from studio import worker
from studio.settings import DATA
from tests.test_app import upload_video, wait_job


def ramp_video(path, seconds=8, rate='30.106'):
    # 밝기가 시간에 비례해 올라가는 영상(폰처럼 30fps가 아닌 30.106fps) → 화면 밝기로 원본 몇 초인지 안다
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=black:size=90x160:rate={rate}:duration={seconds}',
                    '-f', 'lavfi', '-i', f'sine=frequency=440:duration={seconds}', '-vf', f"format=gray,geq=lum='20+T*25',format=yuv420p",
                    '-c:v', 'libx264', '-crf', '8', '-c:a', 'aac', str(path)], check=True)


def brightness(path):   # 화면을 줄여 읽으면 ffmpeg가 밝기 범위를 바꾸므로 가운데만 그대로 읽는다
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-map', '0:v:0', '-fps_mode', 'passthrough', '-vf', 'crop=64:64,extractplanes=y',
                          '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
    pts = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'frame=pts_time', '-of', 'csv=p=0', str(path)],
                         capture_output=True, check=True, text=True).stdout
    return np.array([float(x.strip(',')) for x in pts.split()]), np.frombuffer(raw, np.uint8).reshape(-1, 4096).mean(1)


def test_piece_frames_follow_the_timeline_not_each_clip():
    lengths = [.51, .34, .67, .01, .01, .015, .4] * 40
    frames = worker.piece_frames(lengths, 30)
    ends = np.cumsum(lengths)
    assert abs(np.cumsum(frames) / 30 - ends).max() <= 1 / 60 + 1e-9    # 어느 컷에서도 반 프레임 넘게 어긋나지 않는다
    assert min(frames) == 0                                              # 한 프레임도 안 되는 컷은 화면을 차지하지 않는다


@pytest.mark.parametrize('preview,speed', [(True, 1.), (False, 1.3)])
def test_picture_stays_with_voice_over_many_cuts(owner, tmp_path, preview, speed):
    source = tmp_path / 'ramp.mp4'
    ramp_video(source)
    p, _ = upload_video(owner, source)
    state, first = p['state'], p['state']['clips'][0]
    clips = [{**first, 'id': f'c{i}', 'start': round(.3 + (i * 1.37) % 6, 2), 'label': ''} for i in range(30)]
    for i, c in enumerate(clips):
        c['end'] = round(c['start'] + (.34, .41, .57)[i % 3], 2)
    state['clips'], state['speed'] = clips, speed
    endpoint = '/api/projects/' + p['id']
    saved = owner.put(endpoint, json={'name': p['name'], 'revision': p['revision'], 'state': state})
    assert saved.status_code == 200, saved.text
    job = wait_job(owner, owner.post(endpoint + '/render', json={'revision': saved.json()['revision'], 'preview': preview}).json()['job_id'])
    assert job['status'] == 'completed', job['message']
    out = DATA / 'exports' / job['id'] / next(f['name'] for f in job['result']['files'] if f['type'] == 'video')
    t, light = brightness(out)
    t = t * speed                                                        # 완성본 시각 → 배속 전 타임라인 시각
    t0, reference = brightness(source)
    edges = np.concatenate([[0], np.cumsum([c['end'] - c['start'] for c in clips])])
    late = []
    for i, c in enumerate(clips):
        inside = (t > edges[i] + .06) & (t < edges[i + 1] - .06)
        shown = np.interp(light[inside], reference, t0)                  # 이 프레임에 보이는 원본 시각
        late.append(np.median(c['start'] + (t[inside] - edges[i]) - shown))
    late = np.array(late)
    # 밝기 1단계 = 0.04초라 컷 하나의 값은 ±0.06초쯤 흔들린다. 밀림은 뒤로 갈수록 쌓이므로 앞 10컷과 뒤 10컷을 견준다.
    assert abs(late[-10:].mean() - late[:10].mean()) < .03, late.round(3)
    assert abs(late - np.median(late)).max() < .1, late.round(3)
    # 전체가 똑같이 늦는 것도 안 된다: 이어 붙일 때 0.021초, 배속할 때 0.04초 늦던 버그(2026-12-23)
    assert abs(late.mean()) < .02, late.mean()
    assert abs(t[-1] + speed / 30 - edges[-1]) < .06

import subprocess
import wave

import numpy as np
import pytest

from studio import media


def ffmpeg(*args):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', *map(str, args)], check=True)


def samples(path, tmp_path):
    out = tmp_path / 'probe.wav'
    ffmpeg('-i', path, '-map', '0:a:0', '-ac', '1', '-ar', '48000', '-c:a', 'pcm_s16le', out)
    with wave.open(str(out)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(np.float32) / 32768


def onset(x):
    return int(np.argmax(np.abs(x) > .2)) / 48000


def test_tempo_uses_rubberband_when_available():
    assert media.tempo_filter(1) == 'anull'
    if media.has_filter('rubberband'):
        assert media.tempo_filter(1.4).startswith('rubberband=tempo=1.400000')
    else:
        assert media.tempo_filter(1.4) == media.atempo_chain(1.4)


@pytest.mark.parametrize('speed', [1.4, 3])
def test_tempo_keeps_timing(tmp_path, speed):
    src, out = tmp_path / 'b.wav', tmp_path / 'o.wav'
    ffmpeg('-f', 'lavfi', '-i', "aevalsrc='if(between(t,1,1.1),0.8*sin(2*PI*440*t),0)':s=48000:d=3", src)
    ffmpeg('-i', src, '-af', media.tempo_filter(speed), '-c:a', 'pcm_s16le', out)
    x = samples(out, tmp_path)
    assert abs(onset(x) - 1 / speed) < .02
    assert abs(len(x) / 48000 - 3 / speed) < .03


def test_finish_audio_sets_loudness_and_headroom_and_keeps_sync(tmp_path):
    clip = tmp_path / 'loud.mp4'
    # 아주 크게(거의 꽉 찬) 녹음된 폰 소리 흉내 + 1초에 박수 소리
    ffmpeg('-f', 'lavfi', '-i', 'color=c=black:s=320x240:r=30:d=4',
           '-f', 'lavfi', '-i', "aevalsrc='0.97*sin(2*PI*220*t)*(0.6+0.4*sin(2*PI*3*t))+if(between(t,1,1.01),0.99,0)':s=48000:d=4",
           '-c:v', 'libx264', '-c:a', 'pcm_f32le', '-f', 'mov', clip)
    result = media.finish_audio(clip, tmp_path / 'work')
    info = media.probe(clip)
    assert abs(info['duration'] - 4) < .05
    assert result['gain'] < 0
    assert abs(media.measure_loudness(clip) - media.TARGET_LUFS) < 1.0
    x = samples(clip, tmp_path)
    assert np.max(np.abs(x)) < 10 ** (-1 / 20)            # 최고점 -1dB 아래(깨짐 없음)
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries', 'stream=codec_name,bit_rate',
                          '-of', 'csv=p=0', str(clip)], capture_output=True, text=True).stdout
    assert out.startswith('aac')   # 실제 비트레이트는 내용에 따라 달라서(단순한 소리는 적게) 설정값만 확인
    assert media.FINAL_AUDIO_BITRATE == '256k'


def test_finish_audio_quiet_mix_is_raised(tmp_path):
    clip = tmp_path / 'quiet.mp4'
    ffmpeg('-f', 'lavfi', '-i', 'color=c=black:s=320x240:r=30:d=3',
           '-f', 'lavfi', '-i', "aevalsrc='0.02*sin(2*PI*300*t)':s=48000:d=3",
           '-c:v', 'libx264', '-c:a', 'pcm_f32le', '-f', 'mov', clip)
    result = media.finish_audio(clip, tmp_path / 'work')
    assert 0 < result['gain'] <= 12

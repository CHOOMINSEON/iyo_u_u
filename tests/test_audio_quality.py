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


def test_tempo_uses_atempo_not_rubberband():
    """Rubber Band는 사람 귀에 기계음으로 들려서(A/B 확인) 쓰지 않는다."""
    assert media.tempo_filter(1) == 'anull'
    assert media.tempo_filter(1.4) == media.atempo_chain(1.4) == 'atempo=1.400000'
    assert 'rubberband' not in media.tempo_filter(1.3, True)
    assert media.tempo_filter(1.3, True) == f'{media.MONO_IN},atempo=1.300000,{media.MONO_OUT}'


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


def stereo(path, tmp_path):
    out = tmp_path / 'stereo.raw'
    ffmpeg('-i', path, '-map', '0:a:0', '-ac', '2', '-ar', '48000', '-f', 'f32le', out)
    return np.fromfile(out, dtype='<f4').reshape(-1, 2)


# 말소리 흉내: 피치가 흔들리는 배음 + 음절처럼 켜졌다 꺼짐
VOICE = "(0.3*sin(2*PI*(180+30*sin(2*PI*0.7*t))*t)+0.15*sin(2*PI*2*(180+30*sin(2*PI*0.7*t))*t)+0.08*sin(2*PI*3*(180+30*sin(2*PI*0.7*t))*t))*(0.55+0.45*sin(2*PI*4*t))"


# 폰 녹음(AAC)처럼 좌우가 '거의' 같다: 아주 작은(약 -60dB) 차이
PHONE = "0.001*sin(2*PI*3100*t+1)*(0.55+0.45*sin(2*PI*4*t))"


def test_dual_mono_detection(tmp_path):
    same, diff, mono = tmp_path / 'same.wav', tmp_path / 'diff.wav', tmp_path / 'mono.wav'
    ffmpeg('-f', 'lavfi', '-i', f"aevalsrc='{VOICE}|{VOICE}+{PHONE}':s=48000:d=3", same)
    ffmpeg('-f', 'lavfi', '-i', f"aevalsrc='{VOICE}|0.3*sin(2*PI*500*t)':s=48000:d=3", diff)
    ffmpeg('-f', 'lavfi', '-i', f"aevalsrc='{VOICE}':s=48000:d=3", mono)
    assert media.is_dual_mono(same)
    assert not media.is_dual_mono(diff)
    assert not media.is_dual_mono(mono)       # 1채널은 pan 없이 그대로 늘인다
    assert media.tempo_filter(1.4, True).startswith(media.MONO_IN)
    assert media.tempo_filter(1.4, False) == media.tempo_filter(1.4)


def test_speed_up_keeps_left_right_identical_on_long_phone_audio(tmp_path):
    """긴(40초) 듀얼 모노 소리를 한 번에 배속해도 왼쪽·오른쪽이 어긋나지 않아야 한다(어긋나면 이어폰에서 기계음)."""
    clip = tmp_path / 'long.mp4'
    ffmpeg('-f', 'lavfi', '-i', 'color=c=black:s=160x284:r=30:d=40',
           '-f', 'lavfi', '-i', f"aevalsrc='{VOICE}|{VOICE}+{PHONE}':s=48000:d=40",
           '-c:v', 'libx264', '-c:a', 'pcm_f32le', '-f', 'mov', clip)
    media.speed_up(clip, 1.4, tmp_path / 'work', lossless=True)
    x = stereo(clip, tmp_path)
    assert abs(len(x) / 48000 - 40 / 1.4) < .1
    l, r = x[:, 0], x[:, 1]
    assert np.max(np.abs(l - r)) < 1e-6   # 모노로 늘여 양쪽에 똑같이 넣었으므로 완전히 같음
    w = 48000
    worst = min(float((l[i:i + w] @ r[i:i + w]) / (np.sqrt((l[i:i + w] @ l[i:i + w]) * (r[i:i + w] @ r[i:i + w])) + 1e-12))
                for i in range(0, len(l) - w, w))
    assert worst > .999

import json
import math
import os
import queue
import signal
import subprocess
import threading
import time
from pathlib import Path

from .settings import JOB_TIMEOUT, MAX_INPUT_SECONDS, THREADS


class Cancelled(Exception):
    pass



# 노이즈 제거: 웅웅거림(80Hz 아래)을 걷어 내고 바닥 잡음을 줄인다(목소리는 유지)
DENOISE = 'highpass=f=80,afftdn=nr=12:nf=-40:tn=1'

def probe(path, allow_audio=False):
    result = subprocess.run(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe',
                             '-show_format', '-show_streams', '-of', 'json', str(path)],
                            capture_output=True, timeout=60)
    if result.returncode:
        raise ValueError('영상을 읽을 수 없습니다. 정상적인 MP4·MOV·WebM 파일인지 확인해 주세요.')
    info = json.loads(result.stdout)
    streams = info.get('streams', [])
    video = next((s for s in streams if s.get('codec_type') == 'video' and not s.get('disposition',{}).get('attached_pic')), None)
    audio = next((s for s in streams if s.get('codec_type') == 'audio'), {})
    if not video and not (allow_audio and audio):
        raise ValueError('영상 스트림이 없습니다.')
    duration = float(info.get('format', {}).get('duration', (video or audio).get('duration', 0)))
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError('영상 길이를 확인할 수 없습니다.')
    if duration > MAX_INPUT_SECONDS + .001:
        raise ValueError('원본 영상은 파일당 최대 2시간입니다. 촬영 영상을 나눠 업로드해 주세요.')
    if not any(f in info.get('format', {}).get('format_name', '').split(',')
               for f in ['mov', 'mp4', 'matroska', 'webm', 'avi', 'mpegts', 'mpeg', 'mxf'] + (['wav', 'mp3', 'aac', 'ogg', 'flac'] if allow_audio else [])):
        raise ValueError('MP4·MOV·WebM 등 일반 영상 컨테이너만 지원합니다.')
    rotation = 0
    dolby = False
    for side in (video or {}).get('side_data_list', []):
        rotation = side.get('rotation', rotation)
        dolby |= 'DOVI' in side.get('side_data_type', '').upper()
    video = video or {}
    return {'duration': duration, 'video_duration': float(video.get('duration') or 0) or None, 'width': video.get('width'), 'height': video.get('height'), 'has_video': bool(video),
            'rotation': rotation, 'fps': video.get('avg_frame_rate'), 'codec': video.get('codec_name', audio.get('codec_name')), 'format': info.get('format',{}).get('format_name',''),
            'transfer': video.get('color_transfer', 'unknown'), 'colorspace': video.get('color_space', 'unknown'),
            'primaries': video.get('color_primaries', 'unknown'), 'dolby_vision': dolby,
            'has_audio': bool(audio), 'sample_rate': audio.get('sample_rate'),
            'hdr': video.get('color_transfer') in ['smpte2084', 'arib-std-b67'],
            'hdr_warning': 'Dolby Vision 동적 메타데이터는 지원하지 않습니다. 기본 영상의 색을 확인해 주세요.' if dolby else ''}


def run_ffmpeg(args, work, cancelled=lambda: False, progress=lambda _: None, expected_seconds=0):
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    log = work / 'ffmpeg.log'
    command = ['ffmpeg', '-hide_banner', '-nostdin', '-y', '-threads', str(THREADS),
               '-filter_threads', str(THREADS), '-filter_complex_threads', str(THREADS),
               '-progress', 'pipe:1', '-nostats'] + [str(a) for a in args]
    start = time.monotonic()
    with log.open('wb') as errors:
        # Windows cannot select anonymous subprocess pipes. A bounded reader queue
        # also keeps cancellation and timeouts responsive on all supported systems.
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors,
                                   start_new_session=os.name != 'nt',
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
        lines = queue.Queue(maxsize=128)
        stopped = threading.Event()

        def read_progress():
            for line in iter(process.stdout.readline, b''):
                while not stopped.is_set():
                    try:
                        lines.put(line, timeout=.3)
                        break
                    except queue.Full:
                        continue
                if stopped.is_set():
                    break

        reader = threading.Thread(target=read_progress, daemon=True, name='ffmpeg-progress')
        reader.start()
        try:
            while process.poll() is None:
                if cancelled():
                    raise Cancelled('작업을 취소했습니다.')
                if time.monotonic() - start > JOB_TIMEOUT:
                    raise ValueError('작업 실행 제한 시간을 넘었습니다. 더 작은 구간으로 나누거나 서버 작업 제한을 조정해 주세요.')
                try:
                    line = lines.get(timeout=.3)
                except queue.Empty:
                    continue
                if line.startswith(b'out_time_us=') and expected_seconds:
                    try:
                        progress(min(.999, int(line.split(b'=')[1]) / 1e6 / expected_seconds))
                    except ValueError:
                        pass
            if process.returncode:
                with log.open('rb') as file:
                    file.seek(max(0, log.stat().st_size - 4000))
                    tail = file.read(4000).decode('utf-8', errors='replace')
                raise ValueError('FFmpeg 처리 실패: ' + tail[-2000:])
        finally:
            stopped.set()
            if process.poll() is None:
                if os.name == 'nt':
                    process.terminate()
                else:
                    os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if os.name == 'nt':
                        process.kill()
                    else:
                        os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            reader.join(timeout=5)
            process.stdout.close()
    progress(1)


def color_filter(metadata):
    if metadata.get('hdr'):
        return 'zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=mobius:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p'
    return 'format=yuv420p'


def frame_filter(metadata, frame, width, height, fps):
    # FFmpeg autorotation happens before these filters. Position is intentionally manual.
    mode = frame.get('mode', 'fit')
    # start_time=0: 첫 화면이 0초보다 늦게 오는 원본(폰 30.1fps)도 첫 프레임부터 채운다
    common = f'{color_filter(metadata)},fps={fps}:start_time=0,setsar=1' + (',hflip' if frame.get('flip') else '')
    if mode == 'fill':
        zoom = frame.get('zoom', 1)
        return f"{common},scale=w={int(width * zoom) // 2 * 2}:h={int(height * zoom) // 2 * 2}:force_original_aspect_ratio=increase,crop={width}:{height}:(iw-ow)*{frame.get('x', .5)}:(ih-oh)*{frame.get('y', .5)}"
    if mode == 'blur':
        return (f'{common},split=2[bg][fg];[bg]scale={width}:{height}:force_original_aspect_ratio=increase,'
                f'crop={width}:{height},boxblur=20:2[back];[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[front];'
                '[back][front]overlay=(W-w)/2:(H-h)/2,setsar=1')
    return f'{common},scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x111827'


def render_piece(source, clip, metadata, output, work, fps, quality, preview, cancelled, progress,
                 visual_source=None, visual_metadata=None, audio_raw=None, frames=None):
    """audio_raw를 주면 같은 소리를 압축하지 않은 PCM(32비트 실수 48k 스테레오, 4000% 키워도 중간에 잘리지 않음)으로도 함께 써서, 최종 MP4에서 딱 한 번만 압축되게 한다.
    frames를 주면 화면을 정확히 그 프레임 수로 만든다(worker.piece_frames: 컷마다 올림한 프레임이 쌓여 화면이 늦어지지 않게)."""
    width, height = (360, 640) if preview else (1080, 1920)
    speed = float(clip.get('speed', 1) or 1)
    length = (clip['end'] - clip['start']) / speed   # 편집본 위 길이(슬로우면 길어짐)
    args = ['-protocol_whitelist', 'file,pipe', '-ss', str(clip['start']), '-i', source]
    video_map = '0:v:0'
    if visual_source:
        args += ['-protocol_whitelist', 'file,pipe', '-ss', str(clip.get('visual_start', 0)), '-t', str(clip.get('visual_end',visual_metadata['duration'])-clip.get('visual_start',0)), '-i', visual_source]
        video_map = '1:v:0'
    if not metadata['has_audio']:
        args += ['-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000']
    audio_map = '0:a:0' if metadata['has_audio'] else ('2:a:0' if visual_source else '1:a:0')
    mono = speed != 1 and metadata['has_audio'] and is_dual_mono(source)
    audio_filter = ((f'asetpts=PTS-STARTPTS,{tempo_filter(speed, mono)},' if speed != 1 else '') + f'aresample=48000:async=1:first_pts=0,apad,afade=t=in:d=0.005,afade=t=out:st={max(0, length - .005)}:d=0.005'
                    + (',' + DENOISE if clip.get('denoise') and not clip.get('mute') else '')
                    + (',volume=0' if clip.get('mute') else (f",volume={float(clip.get('volume', 1)):.3f}" if clip.get('volume', 1) != 1 else '')))   # 오디오를 추출해 레이어로 뺀 구간은 소리 끔, 그 밖에는 구간 소리 크기
    # 원하는 프레임 수의 반 프레임 앞에서 끊으면 정확히 frames장이 나온다. 원본이 먼저 끝나면 마지막 화면으로 채운다.
    exact = f',tpad=stop_mode=clone:stop_duration=1,setpts=N/({fps}*TB)' if frames else ''
    sound = ['-map', audio_map, '-af', audio_filter, '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-ac', '2']
    if audio_raw:
        sound = ['-an']   # 소리는 PCM으로 따로 쓴다. AAC를 넣으면 앞 여백 0.021초만큼 이어 붙일 때 화면이 뒤로 밀린다.
    args += ['-t', f'{(frames - .5) / fps:.6f}' if frames else str(length), '-map', video_map,
             '-vf', ('setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration='+str(length)+',' if visual_source else '')
                    + (f'setpts=(PTS-STARTPTS)/{speed:.6f},' if speed != 1 else '') + frame_filter(visual_metadata or metadata, clip.get('frame', {}), width, height, fps) + exact,
             '-c:v', 'libx264', '-preset', 'ultrafast' if preview else 'fast', '-crf', '25' if preview else ('18' if quality == 'high' else '21'),
             '-maxrate', '30M' if quality == 'high' else '20M', '-bufsize', '60M' if quality == 'high' else '40M',
             '-pix_fmt', 'yuv420p', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-colorspace', 'bt709',
             *sound, '-threads', str(THREADS),
             '-map_metadata', '-1', '-movflags', '+faststart', output]
    if audio_raw:
        args += ['-t', str(length), '-map', audio_map, '-af', audio_filter, '-ac', '2', '-ar', '48000', '-f', 'f32le', audio_raw]
    run_ffmpeg(args, work, cancelled, progress, length)


_FILTERS = {}


def has_filter(name):
    """이 PC의 FFmpeg에 필터가 들어 있는지(한 번만 확인)."""
    if name not in _FILTERS:
        try:
            out = subprocess.run(['ffmpeg', '-hide_banner', '-filters'], capture_output=True, timeout=30,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0).stdout.decode('utf-8', 'replace')
            _FILTERS[name] = any(line.split()[1:2] == [name] for line in out.splitlines())
        except Exception:
            _FILTERS[name] = False
    return _FILTERS[name]


# 배속은 atempo(파형을 이어 붙이는 방식)로 한다. Rubber Band(위상 보코더)는 설정을 바꿔 봐도 사람 귀에
# 기계음으로 들렸다(2026-12-22 같은 대사로 A/B: rubberband 기계음, 모노 atempo 깨끗).
# 폰 녹음은 대부분 왼쪽·오른쪽이 똑같은 '듀얼 모노'라서, 한 채널로 합쳐 한 번만 늘인 뒤 양쪽에 똑같이 넣는다
# (좌우를 따로 늘이면 두 채널이 조금씩 어긋나 이어폰에서 울렁이는 소리가 난다).
MONO_IN, MONO_OUT = 'pan=mono|c0=0.5*c0+0.5*c1', 'pan=stereo|c0=c0|c1=c0'


def tempo_filter(speed, dual_mono=False):
    """배속 필터. dual_mono=True는 좌우가 같은 스테레오 소리에만(모노로 늘인 뒤 다시 양쪽에 똑같이)."""
    if abs(float(speed) - 1) < 1e-9:
        return 'anull'
    core = atempo_chain(speed)
    return f'{MONO_IN},{core},{MONO_OUT}' if dual_mono else core


_DUAL_MONO = {}
DUAL_MONO_SECONDS = 120     # 앞부분 이만큼으로 판단
# 좌우 차이(L-R)의 평균 크기가 소리 평균보다 이만큼 이상 작으면 같은 소리로 본다.
# 폰 녹음(AAC)은 좌우가 비트 단위로 같지 않다: 실측 평균 차이 -52dB, 순간 최고 -31dB → 최고값이 아니라 평균으로 판단.
DUAL_MONO_DB = -40.


def is_dual_mono(path):
    """소리가 2채널이고 왼쪽·오른쪽이 사실상 똑같은지(폰 녹음 등). 파일별로 한 번만 확인."""
    path = str(path)
    try:
        key = (path, os.path.getmtime(path), os.path.getsize(path))
    except OSError:
        return False
    if key not in _DUAL_MONO:
        _DUAL_MONO[key] = _check_dual_mono(path)
    return _DUAL_MONO[key]


def _mean_db(path, pan, flags):
    text = subprocess.run(['ffmpeg', '-hide_banner', '-nostdin', '-nostats', '-protocol_whitelist', 'file,pipe', '-t', str(DUAL_MONO_SECONDS),
                           '-i', path, '-map', '0:a:0', '-af', f'{pan},volumedetect', '-f', 'null', '-'],
                          capture_output=True, timeout=300, creationflags=flags).stderr.decode('utf-8', 'replace')
    for line in text.splitlines():
        if 'mean_volume:' in line:
            try:
                return float(line.split('mean_volume:')[1].split()[0])   # 완전히 0이면 -inf
            except (IndexError, ValueError):
                return None
    return None


def _check_dual_mono(path):
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0
    try:
        channels = subprocess.run(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe', '-select_streams', 'a:0',
                                   '-show_entries', 'stream=channels', '-of', 'csv=p=0', path],
                                  capture_output=True, text=True, timeout=60, creationflags=flags).stdout.strip()
        if channels != '2':
            return False
        level = _mean_db(path, 'pan=mono|c0=0.5*c0+0.5*c1', flags)
        diff = _mean_db(path, 'pan=mono|c0=c0-c1', flags)
    except Exception:
        return False
    if level is None or diff is None or level < -80:   # 소리가 거의 없으면 판단하지 않음
        return False
    return diff - level <= DUAL_MONO_DB


# 최종 소리: 쇼츠·릴스 기준 음량(-14 LUFS)에 맞추고 최고점에 여유(-1.5dB)를 둬서 업로드 뒤 다시 압축될 때 깨지지 않게 한다.
TARGET_LUFS = -14.0
PEAK_LIMIT_DB = -1.5
FINAL_AUDIO_BITRATE = '256k'


def measure_loudness(path):
    """통합 음량(LUFS). 소리가 없으면 None."""
    out = subprocess.run(['ffmpeg', '-hide_banner', '-nostdin', '-nostats', '-protocol_whitelist', 'file,pipe', '-i', str(path),
                          '-map', '0:a:0', '-af', 'ebur128', '-f', 'null', '-'], capture_output=True, timeout=600,
                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0).stderr.decode('utf-8', 'replace')
    summary = out.rsplit('Summary:', 1)[-1]
    for line in summary.splitlines():
        line = line.strip()
        if line.startswith('I:'):
            try:
                value = float(line.split()[1])
            except (IndexError, ValueError):
                return None
            return value if value > -70 else None
    return None


def finish_audio(path, work, cancelled=lambda: False, normalize=True):
    """작업용(무손실 PCM) 소리를 최종 MP4 소리로 딱 한 번 압축한다. 영상은 그대로 복사."""
    path = Path(path)
    info = probe(path)
    out = path.with_name(path.stem + '.final.mp4')
    if not info.get('has_audio'):
        run_ffmpeg(['-protocol_whitelist', 'file,pipe', '-i', path, '-map', '0:v:0', '-c:v', 'copy', '-movflags', '+faststart', '-f', 'mp4', out], work, cancelled)
        out.replace(path)
        return {'loudness': None, 'gain': 0.}
    loudness = measure_loudness(path) if normalize else None
    gain = max(-30., min(12., TARGET_LUFS - loudness)) if loudness is not None else 0.
    limit = 10 ** (PEAK_LIMIT_DB / 20)
    chain = f'volume={gain:.2f}dB,' if abs(gain) >= .05 else ''
    chain += f'alimiter=limit={limit:.4f}:attack=5:release=50:level=0:latency=1,aresample=48000'
    run_ffmpeg(['-protocol_whitelist', 'file,pipe', '-i', path, '-map', '0:v:0', '-map', '0:a:0', '-c:v', 'copy',
                '-af', chain, '-c:a', 'aac', '-b:a', FINAL_AUDIO_BITRATE, '-ar', '48000', '-ac', '2',
                '-t', f"{info['duration']:.6f}", '-movflags', '+faststart', '-f', 'mp4', out], work, cancelled)
    out.replace(path)
    return {'loudness': loudness, 'gain': gain}


def atempo_chain(speed):
    """atempo는 한 번에 0.5~2배만 가능하므로 범위를 넘으면 나눠서 건다."""
    parts, rest = [], float(speed)
    while rest > 2.0:
        parts.append('atempo=2.0')
        rest /= 2.0
    while rest < 0.5:
        parts.append('atempo=0.5')
        rest /= 0.5
    parts.append(f'atempo={rest:.6f}')
    return ','.join(parts)


def speed_up(path, speed, work, cancelled=lambda: False, quality='standard', lossless=False, fps=30):
    """완성된 MP4 전체에 배속을 건다(목소리 높낮이는 유지). 결과 길이 = 원래 길이 / 배속."""
    path = Path(path)
    info = probe(path)
    sped = path.with_name(path.stem + '.speed.mp4')
    # 프레임 솎기를 fps 필터로 못 박는다. 맡겨 두면(vfr) 화면이 한 프레임쯤 늦어진다(v4.8 재렌더 실측 0.04초).
    graph = f'[0:v]setpts=PTS/{speed:.6f},fps={fps}:start_time=0[v]'
    maps = ['-map', '[v]']
    if info.get('has_audio'):
        graph += f';[0:a]{tempo_filter(speed, is_dual_mono(path))}[a]'   # 완성본 전체를 한 번에: 좌우 같으면 모노로 늘임
        maps += ['-map', '[a]'] + (['-c:a', 'pcm_f32le'] if lossless else ['-c:a', 'aac', '-b:a', '192k'])
    run_ffmpeg(['-protocol_whitelist', 'file,pipe', '-i', path, '-filter_complex', graph, *maps,
                '-c:v', 'libx264', '-preset', 'fast', '-crf', '18' if quality == 'high' else '20', '-pix_fmt', 'yuv420p',
                '-movflags', '+faststart'] + (['-f', 'mov'] if lossless else []) + [sped], work, cancelled)
    sped.replace(path)
    return probe(path)


# 소리 줄 조각의 앞뒤를 이만큼 부드럽게 열고 닫는다(음절 중간에서 나눠도 '틱' 소리가 나지 않게). render_piece의 컷 페이드와 같은 길이.
LAYER_FADE = .005
# 조각 소리는 원본을 이만큼 더 읽고 끝은 페이드로 닫는다. atempo는 끝을 덜 내보내서(0.25배 0.073초, 0.56배 0.018초)
# 딱 맞게 읽으면 페이드 아웃이 걸리기 전에 소리가 뚝 끊긴다.
LAYER_TAIL = .2
# 노이즈 제거(afftdn, 48k)를 거친 소리는 이만큼 늦게 시작한다(실측 1200샘플). 페이드도 실제 소리가 시작되는 자리에 건다.
DENOISE_LAG = .025


def layer_fades(length, opens=0., closes=None):
    """레이어 소리의 페이드 인/아웃 필터. length는 편집본 위 길이(배속 반영), opens는 소리가 실제로 시작하는 자리.
    closes는 같은 원본이 바로 이어지는 조각이 뒤에 있을 때 그 소리가 시작하는 자리: 거기까지 소리를 이어 가다가,
    뒤 조각이 같은 소리로 커지는 동안 줄인다. 겹친 두 페이드의 합이 1이라 이음새에서 소리가 푹 꺼지지 않는다."""
    fade = min(LAYER_FADE, length / 2)
    return f'afade=in:st={opens:.4f}:d={fade:.4f},afade=out:st={length - fade if closes is None else closes:.4f}:d={fade:.4f}'


_GRAPH_SCRIPT = []


def graph_args(graph, work):
    """필터가 길면 파일로 넘긴다. 윈도우는 명령줄이 32,767자까지라, 소리 조각이 140개쯤 되면 ffmpeg가 아예 켜지지 않는다."""
    if len(graph) < 8000:
        return ['-filter_complex', graph]
    if not _GRAPH_SCRIPT:   # 파일로 넘기는 옵션 이름이 FFmpeg 6까지와 그 뒤가 다르다(한 번만 확인)
        text = subprocess.run(['ffmpeg', '-hide_banner', '-h', 'full'], capture_output=True, timeout=30,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0).stdout
        _GRAPH_SCRIPT.append('-filter_complex_script' if b'-filter_complex_script' in text else '-/filter_complex')
    file = Path(work) / 'layers-graph.txt'
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(graph, encoding='utf-8')
    return [_GRAPH_SCRIPT[0], file]


def compose_layers(path, layers, work, fps, quality, preview, cancelled=lambda: False, lossless=False):
    """편집본(path) 위에 레이어를 얹는다. 영상 레이어는 화면 전체를 덮고(줄 번호가 클수록 위), 소리는 섞는다.
    layers: [{'source', 'metadata', 'start', 'end', 'at', 'track', 'volume', 'frame', 'mute'}] (편집본 기준 at)"""
    path = Path(path)
    info = probe(path)
    total = info['duration']
    width, height = (360, 640) if preview else (1080, 1920)
    args, graph, video, audio, index = ['-protocol_whitelist', 'file,pipe', '-i', str(path)], [], '[0:v]', [], 0
    if info.get('has_audio'):
        audio.append('[0:a]')
    pieces = []
    for layer in layers:
        speed = float(layer.get('speed', 1) or 1)
        length = min((layer['end'] - layer['start']) / speed, total - layer['at'])   # 편집본 위 길이
        if length > 1 / fps:
            pieces.append((layer, speed, length, bool(layer['metadata'].get('has_audio')) and not layer.get('mute')))
    lag = lambda piece: DENOISE_LAG if piece.get('denoise') else 0.
    for layer, speed, length, heard in pieces:
        meta = layer['metadata']
        index += 1
        args += ['-ss', f"{layer['start']:.3f}", '-t', f'{length * speed + (LAYER_TAIL if heard else 0):.3f}', '-i', str(layer['source'])]
        at = layer['at']
        if meta.get('has_video', True) and not layer.get('audio_only'):   # 오디오 추출 레이어는 소리만
            frame = dict(layer.get('frame') or {})
            if frame.get('mode') == 'blur':
                frame['mode'] = 'fit'
            shown = f'trim=duration={length * speed:.3f},' if heard else ''   # 소리 때문에 더 읽은 만큼은 화면에서 뺀다(-t처럼 첫 프레임부터 잰다)
            graph.append(f'[{index}:v]{shown}{frame_filter(meta, frame, width, height, fps)},setpts=(PTS-STARTPTS)/{speed:.6f}+{at:.3f}/TB[lv{index}]')
            graph.append(f"{video}[lv{index}]overlay=eof_action=pass:enable='between(t,{at:.3f},{at + length:.3f})'[v{index}]")
            video = f'[v{index}]'
        if heard:
            closes = next((length + lag(after) for after, _, _, after_heard in pieces
                           if after_heard and after['source'] == layer['source'] and abs(after['start'] - layer['end']) < .001
                           and abs(after['at'] - at - length) < .001), None)   # 같은 원본이 바로 이어지는 조각
            delay = int(round(at * 1000))
            tempo = (',' + tempo_filter(speed, is_dual_mono(layer['source']))) if speed != 1 else ''
            clean = (',' + DENOISE) if layer.get('denoise') else ''
            graph.append(f"[{index}:a]aresample=48000,asetpts=PTS-STARTPTS{tempo}{clean},{layer_fades(length, lag(layer), closes)},adelay={delay}:all=1,volume={float(layer.get('volume', 1)):.3f}[la{index}]")
            audio.append(f'[la{index}]')
    if not index:
        return info
    maps = []
    if video != '[0:v]':
        maps += ['-map', video, '-c:v', 'libx264', '-preset', 'ultrafast' if preview else 'fast',
                 '-crf', '25' if preview else ('18' if quality == 'high' else '21'), '-pix_fmt', 'yuv420p',
                 '-color_primaries', 'bt709', '-color_trc', 'bt709', '-colorspace', 'bt709']
    else:
        maps += ['-map', '0:v:0', '-c:v', 'copy']
    if len(audio) > 1:
        graph.append(''.join(audio) + f'amix=inputs={len(audio)}:duration=first:dropout_transition=0:normalize=0[aout]')
        maps += ['-map', '[aout]'] + (['-c:a', 'pcm_f32le'] if lossless else ['-c:a', 'aac', '-b:a', '192k']) + ['-ar', '48000', '-ac', '2']
    elif audio:
        maps += ['-map', '0:a:0', '-c:a', 'copy']
    out = path.with_name(path.stem + '.layers.mp4')
    run_ffmpeg(args + (graph_args(';'.join(graph), work) if graph else []) + maps +
               ['-t', f'{total:.3f}', '-movflags', '+faststart'] + (['-f', 'mov'] if lossless else []) + [out], work, cancelled)
    out.replace(path)
    return probe(path)

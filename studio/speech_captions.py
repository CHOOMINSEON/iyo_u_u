"""들리는 소리 그대로 자막 만들기.

원본별 인식(analyze)은 메인 구간의 원음만 자막으로 옮긴다. 그래서 대사를 오디오 조각(레이어)으로 깔고
메인 구간 소리를 끈 편집, 구간 속도를 바꾼 편집에서는 자막이 하나도 안 나왔다(붕어빵 3종 v6: 77구간 전부
음소거·1.4배속, 대사는 레이어 30개 → '인식된 대사가 없어요'). 여기서는 편집본에서 실제로 들리는 소리
(구간·레이어·속도·소리 크기가 다 반영된 미리보기 소리)를 한 번 인식해 편집 시간 그대로 자막을 만든다.
"""
import re

# 무음·부스럭 구간에서 Whisper가 지어내는 문장(실측: '한글자막 by…', '시청해 주셔서 감사합니다')
HALLUCINATIONS = ('시청해 주셔서', '시청해주셔서', '구독과 좋아요', '구독 좋아요', '한글자막', '자막 제공', 'MBC 뉴스',
                  '다음 영상에서 만나요', '감사합니다.')
END = re.compile(r'[.!?。…~]$')


def transcribe(model, audio, prompt='', hotwords='', beam=5, cancelled=lambda: None):
    """16kHz 모노 float32 소리 → 단어 목록(편집 시간 초)."""
    segments, _ = model.transcribe(audio, language='ko', word_timestamps=True, beam_size=beam, vad_filter=True,
                                   vad_parameters={'min_silence_duration_ms': 250, 'speech_pad_ms': 120},
                                   initial_prompt=prompt[:1000] or None, hotwords=hotwords[:1000] or None,
                                   condition_on_previous_text=False, hallucination_silence_threshold=1.,
                                   no_speech_threshold=.6)
    words = []
    for segment in segments:
        cancelled()
        text = (segment.text or '').strip()
        if segment.no_speech_prob > .6 and segment.avg_logprob < -.8:
            continue
        if any(h in text for h in HALLUCINATIONS) and len(text) <= 25 and segment.avg_logprob < -.4:
            continue
        for w in segment.words or []:
            if w.end > w.start and w.word.strip():
                words.append({'start': float(w.start), 'end': float(w.end), 'text': w.word,
                              'confidence': round(float(w.probability), 4)})
    return words


GOOD_END = re.compile(r'(요|다|고|데|서|면|죠|네|까|게|지|니다|는데|은데|니까|거든|어|아)[?!.,~]*$')


def _split_run(run, target, max_words):
    """쉼 없이 이어진 말 한 덩어리를 자막 여러 개로 나눈다. 길이가 고르고, 말 끝(~요·~고·~데)에서 끊기게
    (실측: 글자 수로만 끊으니 '하고요', '같아요'만 따로 나오고 '이번엔 비비고 건데 약간'처럼 문장 중간에서 끊겼다)."""
    n = len(run)
    size = [len(w['text'].strip()) for w in run]
    best = [(0., None)] + [(float('inf'), None)] * n
    for j in range(1, n + 1):
        for i in range(max(0, j - max_words), j):
            chars = sum(size[i:j]) + (j - i - 1)
            if chars > target + 3 and j - i > 1:
                continue
            cost = best[i][0] + (target * .8 - chars) ** 2 / target
            if j < n and not GOOD_END.search(run[j - 1]['text'].strip()):
                cost += 6   # 말 중간에서 끊김
            if j - i == 1 and size[i] <= 3 and n > 1:
                cost += 8   # 한 어절짜리 짧은 자막
            if cost < best[j][0]:
                best[j] = (cost, i)
    cuts, j = [], n
    while j:
        i = best[j][1]
        cuts.append(run[i:j])
        j = i
    return cuts[::-1]


def captions_from_words(words, length, target=14, max_words=4, pause=.35):
    """단어 → 짧은 한 줄 자막(2~4어절, 한 문장만). 쉼·문장 끝에서 먼저 끊고, 긴 말은 고르게 나눈다."""
    target = max(8, min(30, int(target)))
    runs, bucket = [], []
    for w in sorted(words, key=lambda x: x['start']):
        if bucket and w['start'] - bucket[-1]['end'] > pause:
            runs.append(bucket)
            bucket = []
        bucket.append(w)
        if END.search(w['text'].strip()):
            runs.append(bucket)
            bucket = []
    if bucket:
        runs.append(bucket)
    groups = [g for run in runs for g in _split_run(run, target, max_words)]
    items = []
    for g in groups:
        text = re.sub(r'\s+', ' ', ''.join(x['text'] for x in g)).strip()
        text = re.sub(r'[.,。]+$', '', text).strip()   # 숏폼 자막은 마침표·쉼표를 빼고 ?!는 둔다
        if not text:
            continue
        low = min(x['confidence'] for x in g)
        items.append({'start': max(0., g[0]['start']), 'end': min(length, g[-1]['end']), 'text': text,
                      'confidence': low, 'review': low < .6})
    for a, b in zip(items, items[1:] + [None]):
        limit = b['start'] if b else length
        if a['end'] - a['start'] < .6:
            a['end'] = min(limit, a['start'] + .6)   # 너무 빨리 사라지지 않게 최소 0.6초
        if b and 0 < b['start'] - a['end'] < .25:
            a['end'] = b['start']                    # 짧은 틈은 메워 깜박이지 않게
        a['end'] = min(a['end'], limit)
        a['start'], a['end'] = round(a['start'], 3), round(a['end'], 3)
    return [c for c in items if round(c['end'] * 1000) > round(c['start'] * 1000)]

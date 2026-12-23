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
JOSA = re.compile(r'(은|는|이|가|을|를|도|만|에|로|랑|의|보다|처럼|한|것)[?!.,~]*$')
SENTENCE = re.compile(r'(?:[가-힣](?:요|죠|네|까)|니다)[?!.,~]*$')   # 문장이 끝나는 어절(…요/니다)
CLAUSE = re.compile(r'[가-힣](?:는데|은데|던데|고요|거나|지고|다면|라면|하면)[?!.,~]*$')   # 이어 말하는 끝

# 사용자가 캡컷에서 직접 넣은 자막 99개(귀멸의칼날 5종 최종본, 2026-12-23) 실측
START_LAG = .12     # 인식기의 단어 시작이 실제 자막 시작보다 평균 0.12초 빠르다(완성본 시간 기준). 그대로 쓰면 자막이 먼저 튀어나온다
CUT_SNAP = .15      # 자막 99개 중 59개가 컷과 같은 프레임에 바뀐다 → 가까운 컷에 붙인다
FLASH = .3          # 이보다 짧게 뜨는 자막은 읽을 수 없다(최종본 자막의 가장 짧은 축)
SHOWN = .65         # 자막 하나가 떠 있는 시간(완성본 기준, 실측 중앙값 0.57초)


def _split_run(run, target, max_words, speed=1.):
    """쉼 없이 이어진 말 한 덩어리를 짧은 자막 여러 개로 나눈다(1~2어절, 말 끝·조사에서 끊기).

    최종본 자막과 끊는 자리 일치율(F1): 예전 방식(목표 14자) 0.55 → 0.86. 글자 수만 보지 않고 떠 있는 시간도 같이 본다
    (천천히 말한 '퀄리티가'는 혼자, 빨리 말한 '진짜 잘 어울려요'는 세 어절).
    """
    n = len(run)
    texts = [w['text'].strip() for w in run]
    size = [len(t) for t in texts]
    aim = max(4., target * .75)
    best = [(0., None)] + [(float('inf'), None)] * n
    for j in range(1, n + 1):
        for i in range(max(0, j - max_words), j):
            chars = sum(size[i:j]) + (j - i - 1)
            if chars > target * 1.5 and j - i > 1:
                continue
            seconds = (run[j - 1]['end'] - run[i]['start']) / speed
            cost = best[i][0] + (aim - chars) ** 2 / aim + 6.8 * (seconds - SHOWN) ** 2
            if j < n and not GOOD_END.search(texts[j - 1]):
                cost += 2 if JOSA.search(texts[j - 1]) else 4   # 말 중간에서 끊김
            if j - i == 1 and size[i] <= 2 and n > 1:
                cost += 2   # 한두 글자만 따로
            for k in range(i, j - 1):   # 문장이 끝났는데 다음 말까지 한 자막에 담지 않는다('같아요 맛있습니다')
                cost += 8 if SENTENCE.search(texts[k]) else 4 if CLAUSE.search(texts[k]) else 0
            if cost < best[j][0]:
                best[j] = (cost, i)
    cuts, j = [], n
    while j:
        i = best[j][1]
        cuts.append(run[i:j])
        j = i
    return cuts[::-1]


def _no_flash(items, target, speed):
    """0.3초도 못 떠 있는 자막을 없앤다: 같은 말이면 앞 자막에 붙이고, 아니면 앞 자막의 시간을 나눠 받는다.

    귀멸의칼날 5종 자동 편집: '밸런스는 나쁘지' 다음 '않아'가 바로 뒤 컷에 밀려 0.08초만 번쩍였다.
    """
    out = []
    for k, c in enumerate(items):
        after = items[k + 1]['start'] if k + 1 < len(items) else c['end']
        if out and after - c['start'] < FLASH * speed:
            a = out[-1]
            if a['run'] == c['run'] and len(a['text']) + 1 + len(c['text']) <= target * 1.7:
                a.update(end=c['end'], text=a['text'] + ' ' + c['text'], confidence=min(a['confidence'], c['confidence']),
                         review=a['review'] or c['review'])
                continue
            c['start'] = min(c['start'], max(a['start'] + FLASH * speed, after - FLASH * speed))
            a['end'] = min(a['end'], c['start'])
        out.append(c)
    return [{k: v for k, v in c.items() if k != 'run'} for c in out]


def captions_from_words(words, length, target=8, max_words=4, pause=.35, cuts=(), speed=1., breaks=()):
    """단어 → 짧은 한 줄 자막(1~2어절). 쉼·문장 끝에서 먼저 끊고, 말 시작에 맞춰 띄우고, 가까운 컷에 붙인다.

    breaks: 편집본에서 다른 문장으로 넘어가는 컷 시각들. 앞뒤 말을 한 자막에 섞지 않는다('스테이크버거 / 제가 편의점…').
    cuts: 편집본의 컷 시각들(배속 전). speed: 최종 속도. 시간 값들은 완성본 기준이라 배속 전 시간으로 늘려 쓴다."""
    target = max(6, min(30, int(target)))
    words, runs, bucket, turn = sorted(words, key=lambda x: x['start']), [], [], {}
    for t in breaks:   # 인식기 시간은 조금씩 어긋난다: 컷에서 가장 가까운 단어 사이(말이 끝난 자리 우선)에서 끊는다
        off = {k: abs(words[k]['start'] + START_LAG * speed - t) for k in range(1, len(words))}
        i = min(off, key=lambda k: off[k] - (.15 * speed if GOOD_END.search(words[k - 1]['text'].strip()) else 0), default=None)
        if i is not None and off[i] <= .3 * speed:
            turn[i] = t
    for i, w in enumerate(words):
        if bucket and (w['start'] - bucket[-1]['end'] > pause or i in turn):
            runs.append(bucket)
            bucket = []
        bucket.append(w)
        if END.search(w['text'].strip()):
            runs.append(bucket)
            bucket = []
    if bucket:
        runs.append(bucket)
    joined = {words[i]['start']: t for i, t in turn.items() if t < words[i]['end']}
    groups = [(n, g) for n, run in enumerate(runs) for g in _split_run(run, target, max_words, speed)]
    items, cuts, last = [], sorted({0., *cuts}), -1.
    for n, g in groups:
        text = re.sub(r'\s+', ' ', ''.join(x['text'] for x in g)).strip()
        text = re.sub(r'[.,。]+$', '', text).strip()   # 숏폼 자막은 마침표·쉼표를 빼고 ?!는 둔다
        if not text:
            continue
        low = min(x['confidence'] for x in g)
        end = g[-1]['end'] + START_LAG * speed
        start = max(0., g[0]['start'] + START_LAG * speed)
        near = min(cuts, key=lambda c: abs(c - start), default=None)
        if g[0]['start'] in joined:   # 이어 붙인 컷에서 시작하는 말은 그 컷과 같이 뜬다
            start = joined[g[0]['start']]
        elif near is not None and abs(near - start) <= CUT_SNAP * speed and near < end - .1:
            start = near
        start = min(max(start, last + .1), max(0., length - .1))   # 순서가 뒤집히거나 겹치지 않게
        last = start
        items.append({'start': start, 'end': min(length, max(end, start + .1)), 'text': text,
                      'confidence': low, 'review': low < .6, 'run': n})
    items = _no_flash(items, target, speed)
    for a, b in zip(items, items[1:] + [None]):
        limit = b['start'] if b else length
        if a['end'] - a['start'] < .6 * speed:
            a['end'] = min(limit, a['start'] + .6 * speed)   # 너무 빨리 사라지지 않게 최소 0.6초
        if b and 0 < b['start'] - a['end'] < .4 * speed:
            a['end'] = b['start']                    # 짧은 틈은 메워 깜박이지 않게(최종본은 자막이 비는 프레임이 없다)
        a['end'] = min(a['end'], limit)
        a['start'], a['end'] = round(a['start'], 3), round(a['end'], 3)
    return [c for c in items if round(c['end'] * 1000) > round(c['start'] * 1000)]

from studio import speech_captions as sc, timeline


def w(t, text, d=.3, p=.95):
    return {'start': t, 'end': t + d, 'text': text, 'confidence': p}


def test_short_one_line_captions_break_at_pauses_and_endings():
    words = [w(0, ' 이번엔'), w(.3, ' 비비고'), w(.6, ' 건데'), w(.9, ' 약간'), w(1.2, ' 십원빵'), w(1.5, ' 느낌'),
             w(1.8, ' 나기도'), w(2.1, ' 하고요.'), w(3.5, ' 맛있어요')]
    items = sc.captions_from_words(words, 5)
    texts = [c['text'] for c in items]
    assert texts[-1] == '맛있어요'                       # 1.1초 쉼 뒤는 새 자막
    assert all(len(t) <= 17 for t in texts)               # 한 줄 길이
    assert not any(t in ('하고요', '건데') for t in texts)  # 한 어절만 따로 떨어지지 않음
    assert not any(t.endswith('.') for t in texts)        # 마침표는 뺀다
    timeline.validate_captions(items, 5)                  # 겹침·역전 없음
    assert items[0]['start'] == 0


def test_captions_never_pass_video_end_and_keep_minimum_time():
    items = sc.captions_from_words([w(4.9, ' 끝', d=.05)], 5)
    assert items and items[0]['end'] <= 5 and items[0]['end'] - items[0]['start'] >= .09


def test_captions_follow_the_final_cut_style():
    # 귀멸의칼날 5종 최종본의 실제 말 시각(1.3배속 뒤, 초)과 사용자가 캡컷에서 직접 나눈 자막
    said = [('생각보다', 6.838, 7.238), ('하나도', 7.238, 7.546), ('안', 7.546, 7.654), ('뻑뻑하고요', 7.654, 8.177), ('우유랑', 24.548, 25.04),
            ('먹으면', 25.04, 25.271), ('진짜', 25.271, 25.441), ('잘', 25.441, 25.61), ('어울릴', 25.61, 25.826), ('것', 25.826, 25.887),
            ('같아요', 25.887, 26.072), ('7점', 26.072, 26.442), ('드릴게요', 26.442, 26.611)]
    want = [('생각보다 하나도', 6.87), ('안 뻑뻑하고요', 7.63), ('우유랑 먹으면', 24.70), ('진짜 잘 어울릴', 25.37), ('것 같아요', 25.80), ('7점 드릴게요', 26.20)]
    words = [{'start': a * 1.3, 'end': b * 1.3, 'text': ' ' + t, 'confidence': .9} for t, a, b in said]
    items = sc.captions_from_words(words, 60, cuts=[x * 1.3 for x in (6.87, 7.37, 24.70, 26.20)], speed=1.3)
    assert [c['text'] for c in items] == [t for t, _ in want]
    assert all(abs(c['start'] / 1.3 - t) < .16 for c, (_, t) in zip(items, want))   # 예전에는 최대 0.45초 먼저 떴다
    assert abs(items[2]['start'] / 1.3 - 24.70) < .002                              # 컷과 같은 순간에 바뀐다
    timeline.validate_captions(items, 60)


def test_no_words_no_captions():
    assert sc.captions_from_words([], 10) == []


def _said(*rows):
    return [{'start': a, 'end': b, 'text': ' ' + t, 'confidence': .9} for t, a, b in rows]


def test_caption_does_not_mix_two_sentences_joined_by_a_cut():
    # 귀멸의칼날 5종 자동 편집: 이어 붙인 컷이라 쉼이 없고 인식기도 마침표를 안 찍어 '버거 제가'가 한 자막이 됐다
    words = _said(('카이가쿠', 27.2, 27.7), ('스테이크', 27.7, 28.0), ('버거', 28.0, 28.26), ('제가', 28.26, 28.7), ('편의점', 28.7, 29.1), ('햄버거를', 29.1, 29.6))
    assert any('버거 제가' in c['text'] for c in sc.captions_from_words(words, 40, cuts=[27.0, 28.38]))
    items = sc.captions_from_words(words, 40, cuts=[27.0, 28.38], breaks=[28.38])
    assert not any('버거 제가' in c['text'] for c in items), items
    assert any(c['text'].startswith('제가') and abs(c['start'] - 28.38) < .01 for c in items), items
    timeline.validate_captions(items, 40)


def test_caption_never_flashes():
    items = [{'start': 51.01, 'end': 51.56, 'text': '밸런스는 나쁘지', 'confidence': .9, 'review': False, 'run': 1},
             {'start': 51.56, 'end': 51.64, 'text': '않아', 'confidence': .5, 'review': True, 'run': 1},
             {'start': 51.64, 'end': 52.2, 'text': '이거는 7점', 'confidence': .9, 'review': False, 'run': 2}]
    out = sc._no_flash([dict(c) for c in items], 8, 1.)
    assert [c['text'] for c in out] == ['밸런스는 나쁘지 않아', '이거는 7점'] and out[0]['review']
    items[1]['run'] = 2                                                     # 다른 말이면 합치지 않고 시간을 나눠 받는다
    out = sc._no_flash([dict(c) for c in items], 8, 1.)
    assert len(out) == 3 and out[1]['start'] <= 51.35 and out[0]['end'] <= out[1]['start'] and all('run' not in c for c in out)


def test_break_follows_the_recognizer_lag():
    # 인식기는 '저는'을 컷(38.31)보다 0.2초 먼저 적는다. 컷 시각에 가장 가까운 '이'에서 끊으면 '않은데 저는 / 이 피클이'가 된다
    words = _said(('나쁘지', 37.5, 37.8), ('않은데', 37.8, 38.1), ('저는', 38.1, 38.36), ('이', 38.36, 38.5), ('피클이', 38.5, 39.0))
    items = sc.captions_from_words(words, 40, cuts=[38.31], breaks=[38.31])
    assert [c['text'] for c in items][:1] == ['나쁘지 않은데'] and items[1]['text'].startswith('저는') and items[1]['start'] == 38.31, items

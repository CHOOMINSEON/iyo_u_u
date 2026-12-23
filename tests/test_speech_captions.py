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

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


def test_no_words_no_captions():
    assert sc.captions_from_words([], 10) == []

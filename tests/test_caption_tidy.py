from studio import timeline


def test_fragmented_captions_become_one_sentence():
    items = [
        {'id': 'a', 'start': 0, 'end': .4, 'text': '비교해봤습니다'},
        {'id': 'b', 'start': .4, 'end': .401, 'text': '세 가지 브랜드를'},
        {'id': 'c', 'start': 2.11, 'end': 2.45, 'text': '세 가지 브랜드를'},
        {'id': 'd', 'start': 2.45, 'end': 2.8, 'text': ' 세 가지 브랜드를'},
        {'id': 'e', 'start': 2.8, 'end': 2.96, 'text': '세 가지 브랜드를'},
        {'id': 'f', 'start': 2.99, 'end': 3.15, 'text': '팥이랑 슈크림을 골라서'},
    ]
    out = timeline.tidy_captions(items)
    assert [(c['start'], c['end'], c['text']) for c in out] == [
        (0, .4, '비교해봤습니다'), (2.11, 2.96, '세 가지 브랜드를'), (2.99, 3.15, '팥이랑 슈크림을 골라서')]


def test_same_sentence_far_apart_stays_separate():
    items = [{'id': 'a', 'start': 0, 'end': 1, 'text': '맛있어요'}, {'id': 'b', 'start': 3, 'end': 4, 'text': '맛있어요'}]
    assert len(timeline.tidy_captions(items)) == 2

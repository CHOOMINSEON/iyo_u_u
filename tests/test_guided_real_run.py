"""귀멸의칼날 5종 원본(37분)을 실제로 끝까지 돌려 보고 나온 결함들(2026-12-23). 문장·시각은 실제 받아쓰기에서 가져왔다."""
import numpy as np

from studio import guided


def words(text, start, step=.3, gap=0.):
    return [{'id': f'{start}-{i}', 'text': ' ' + t, 'start': start + i * (step + gap), 'end': start + i * (step + gap) + step, 'confidence': .95}
            for i, t in enumerate(text.split())]


def heard(text, start, step=.3):
    return [[start + i * step, start + i * step + step, t] for i, t in enumerate(text.split())]


def tail(a, b, gap=.3):
    x, y = heard(a, 10.), None
    end = x[-1][1]
    y = heard(b, end + gap)
    return guided.broken_tails([(10., end, x), (end + gap, y[-1][1], y)]), end


def rules():
    return guided.parse_guideline(guided.default_for('product_mukbang'), 'product_mukbang')


def frame(start, end, tags=(), packaging=.2):
    sims = {k: .2 for k in ('packaging', 'product_full', 'holding', 'crosssection', 'cream', 'eating')}
    sims['packaging'] = packaging
    return {'id': f'{int(start * 1e6):012d}', 'start': start, 'end': end, 'shot': 0, 'tags': {t: .9 for t in tags}, 'ocr': [], 'scene_cut': False, 'similarities': sims}


def test_restart_heard_with_different_letters_is_cut():
    for a, b in (('김혈의 칸의 콜라오빵도', '김여래 칼라 콜라보빵도 일반 빵처럼 맛있을까요?'), ('저는 제니츠 컷', '제니츠 크림 카스테라가 제일 맛있는 것 같아요'),
                 ('근데 약간 심심한', '약간 심심함만 난'), ('평균을 갖고', '제 편견을 갖고 햄버거는 잘 안 사 먹었거든요?')):
        cut, end = tail(a, b)
        assert len(cut) == 1 and abs(cut[0][1] - end) < .01, (a, cut)


def test_different_words_are_not_taken_for_a_restart():
    for a, b in (('커스터드 크림이랑', '카스테라가 진짜 잘 어울려요.'), ('못 맥혀가지고', '식감이 살짝 느껴지면서'), ('전체적인 밸런스는', '나쁘지 않은데'),
                 ('이거는 7점 드릴게요', '이거는 8점 드릴게요 아')):
        assert tail(a, b)[0] == [], (a, b)
    assert tail('근데 약간 심심한', '약간 심심함만 난', gap=5.)[0] == []   # 한참 뒤에 한 말은 다시 말한 것이 아니다


def test_sentence_said_across_a_pause_is_joined_and_repeat_dropped():
    w = words('와 제가', 1465.) + words('제가 편의점 햄버거를 거의 10년 만에 먹는 것 같은데', 1470.8)
    s = guided.split_sentences(w, 2200, join=True)
    assert [x['text'] for x in s] == ['와 제가 편의점 햄버거를 거의 10년 만에 먹는 것 같은데']
    assert s[0]['skips']                                                   # 앞의 '제가' 소리도 뺀다
    assert len(guided.split_sentences(w, 2200)) == 2                       # 다른 유형은 예전 그대로


def test_lone_fragments_are_dropped_and_phrase_repeat_kept_once():
    s = guided.split_sentences(words('이렇게', 979.7) + words('벗겨야 돼요.', 998.9), 2200, join=True)
    assert [x['text'] for x in s] == ['벗겨야 돼요.'], s
    s = guided.split_sentences(words('먼저 제니츠 먼저 제니츠 커스터드 크림 카스테라.', 308.), 2200, join=True)
    assert [x['text'] for x in s] == ['먼저 제니츠 커스터드 크림 카스테라.']


def test_first_word_time_follows_the_separate_listening():
    # 전체 인식은 '오직'을 252.8초에 적었지만 실제로는 255.8초에 말했다
    w = words('오직', 252.8) + words('맛으로만 다섯 종류를 비교해 보겠습니다.', 256.1)
    fixed, skips = guided.retime_heads(w, {'x': heard('오직 맛으로만 다섯 종류를 비교해 보겠습니다.', 255.8)})
    assert abs(fixed[0]['start'] - 255.8) < .01 and skips
    same, none = guided.retime_heads(w, {'x': heard('전혀 다른 말을 했어요', 255.8)})
    assert same == w and none == []


def test_sentence_start_reaches_back_only_to_a_real_silence():
    db = np.full(2000, 40., dtype=np.float32)
    db[880:1200] = 80.                                                     # '살짝 뻑뻑한 감은': 감지는 10.46초부터, 실제는 8.8초부터
    env = {'rate': 100, 'db': db, 'floor': 40., 'voice': 80.}
    assert abs(guided.speech_head(env, 10.46) - 8.75) < .03
    db[:1200] = 80.                                                        # 계속 시끄러우면(씹는 소리) 말 시작을 알 수 없으니 0.6초까지만
    assert 9.75 < guided.speech_head(env, 10.46) < 9.95


def _bread():
    """포장을 들고 이름 → 말없이 40초 뜯고 데움 → 단면 → 먹방 → 소감 → 점수. 두 제품."""
    w, fr = words('콜라보빵도 일반 빵처럼 맛있을까요?', 2.) + words('띠부씰 때문에 사는 분들이 많겠지만.', 6.) + words('오직 맛으로만 비교해 보겠습니다.', 10.), []
    for k, name in enumerate(('제니츠 커스터드 카스테라.', '탄지로 초코 회오리빵.')):
        t = 20. + 150 * k
        w += words(name, t) + words('이거 누구더라?', t + 105) + words('크림맛이 살짝 느껴져서 맛있어요.', t + 110) + words('이거는 9점 드릴게요.' if k == 0 else '이거는 7점 드릴게요.', t + 125)
        fr += [frame(t + s, t + s + 1, ('eating',) if s == 12 else ()) for s in range(10, 45)]           # 뜯는 중: 태그 하나는 잘못 붙은 것
        fr += [frame(t + s, t + s + 1, ('crosssection',)) for s in range(55, 58)]
        fr += [frame(t + s, t + s + 1, ('eating',) if s % 4 == 0 else ()) for s in range(65, 100)]
    a = {'id': 'v', 'name': '원본.mp4', 'status': 'ready', 'analysis': {'words': w, 'transcribed': True},
         'metadata': {'duration': 330., 'has_video': True, 'has_audio': True, 'width': 1080, 'height': 1920, 'rotation': 0}}
    return a, fr


def test_eating_footage_comes_from_tag_clusters_not_from_silence():
    a, fr = _bread()
    bed = guided._bed_footage([{'kind': 'speech', 'labels': ['score'], 'speech_start': t, 'speech_end': t + 1} for t in (145., 295.)], fr, a, 330.)
    bites = [(u['start'], u['end']) for u in bed if u['bed'] == 'bites']
    assert len(bites) == 2 and 86 <= bites[0][0] <= 88 and bites[0][1] <= 121 and 236 <= bites[1][0] <= 238, bites
    holds = [u['start'] for u in bed if u['bed'] == 'hold']
    assert len(holds) == 2 and 74 <= holds[0] <= 78, holds
    assert guided._bed_footage([], [frame(12, 13, ('eating',))], a, 330.) is None   # 태그가 모인 곳이 없으면 예전 방식으로


def test_plan_keeps_hook_names_tasting_and_scores():
    a, fr = _bread()
    clips = guided.plan([a], {**rules(), 'target': (6, 8)}, {'v': fr}, {})['clips']
    said = ' / '.join(dict.fromkeys(c['guided']['units'][0]['text'] for c in clips))
    for part in ('맛있을까요', '비교해 보겠습니다', '카스테라', '회오리빵', '크림맛이', '9점', '7점'):
        assert part in said, (part, said)
    assert '띠부씰' not in said and '누구더라' not in said, said
    shown = [c['visual_start'] for c in clips if c.get('visual_asset_id')]
    assert shown and not any(30 <= t < 65 or 180 <= t < 215 for t in shown), shown   # 봉지 뜯는 화면은 안 깔린다
    face = [c for c in clips if any(k in c['guided']['units'][0]['text'] for k in ('카스테라', '회오리빵', '점 드릴'))]
    assert face and not any(c.get('visual_asset_id') for c in face)


def test_name_take_with_the_package_in_hand_wins():
    # 1263초에는 방을 걸어가며, 1280초에는 봉지를 들고 말했다. 인식기는 뒤의 것을 '스테이크버거.'로만 적었다
    def unit(text, a, b, drop=None):
        return {'kind': 'speech', 'text': text, 'labels': ['chat'], 'role': 'chat', 'start': a, 'end': b, 'speech_start': a, 'speech_end': b, 'drop': drop, 'pauses': []}
    walk, hand = unit('카이가쿠 스테이크버거.', 1263.5, 1266.), unit('스테이크버거.', 1280.7, 1281.7, ('restart', '끊긴 시도'))
    fr = [frame(t, t + 1, packaging=.21) for t in range(1262, 1268)] + [frame(t, t + 1, packaging=.27) for t in range(1279, 1283)]
    guided._name_on_camera([walk, hand], fr, [(1279.9, 1281.7)], None)
    assert walk['drop'] and not hand['drop'] and hand['text'] == '카이가쿠 스테이크버거.' and hand['start'] <= 1280.

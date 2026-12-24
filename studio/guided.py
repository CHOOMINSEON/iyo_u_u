"""편집 지침 기반 자동 편집 (규칙 기반, LLM 불필요).

입력: 실제 발화 단어(시간 포함), 프레임 장면 인덱스, 제품 근거, 편집 지침, 영상 유형.
출력: 타임라인 구간(clips) + 구간별 근거·삭제 이유·확인 필요 목록.

원칙
- 실제로 말하지 않은 평가·결론은 만들지 않고, 없으면 `missing`에 적는다.
- 표정·음식 화면만으로 맛·재구매를 판단하지 않는다. 평가는 실제 발화로만 분류한다.
- 숫자·부정 표현이 다른 문장은 '반복'으로 보지 않는다.
- 문장 중간은 자르지 않는다. 목표 길이를 못 맞추면 경고하고 그대로 둔다.
이 모듈은 FastAPI/모델 없이 순수 Python으로 동작한다(테스트 가능).
"""
import difflib
import math
import re

from . import workflow_files
from .guided_texts import OLD_TYPE_GUIDELINES, TYPE_GUIDELINES

# 기본 편집 지침 = 원테이크 먹방 리뷰 지침. 유형별 지침은 guided_texts.TYPE_GUIDELINES.
DEFAULT_GUIDELINE = TYPE_GUIDELINES['oneshot']

# 이전 기본 지침(여러 종류 영상용). 이 지침이 저장된 프로젝트는 화면에서 새 기본 지침으로 바꿔 보여준다.
DEFAULT_GUIDELINE_GENERAL = """업로드한 영상에서 중요한 부분을 골라 세로 9:16 숏폼으로 편집해줘.

목표 길이는 30~90초로 하되, 중요한 평가나 발언, 문장 끝을 자르면서 억지로 길이를 맞추지 마. 내용이 짧으면 짧은 대로 두고, 길이를 채우려고 의미 없는 장면을 넣지 마.

먼저 영상을 보고 무엇을 다루는 영상인지(제품 리뷰, 음식 시식, 행사·장소 방문, 브이로그, 정보 설명 등) 파악한 뒤 그에 맞게 편집해줘.

남길 장면:
- 영상의 핵심 질문이나 가장 강한 반응·평가가 담긴 장면 (첫 장면 후보)
- 다루는 대상(제품, 음식, 장소, 사람, 무대)이 잘 보이는 장면과 이름·포장·간판이 읽히는 장면
- 대상을 실제로 써보거나 먹거나 체험하는 순간
- 체험 직후 맛, 식감, 사용감, 분위기를 구체적으로 말하는 발화
- 가격, 장점, 아쉬운 점, 비교를 설명하는 구간
- 현장에서 다른 사람이 한 말이나 웃긴 상황 (현장음 그대로)
- 실제로 말한 최종 결론, 추천, 재구매·재방문 의사, 댓글 질문

줄일 부분:
- 촬영 준비, 카메라 조정, 의미 없는 대기, 이동
- 불필요하게 반복한 설명, 같은 동작이나 시식의 반복 (가장 반응이 분명한 한 번만 남기기)
- 말실수 후 다시 말한 경우 앞의 실패한 부분
- 장면 설명에 필요하지 않은 긴 무음
- 길이가 넘치면 포장 뜯기, 전경, 입장, 이동 장면부터 줄이기

단, 클로즈업, 단면, 개봉, 결과 공개, 시식·체험 순간, 무대 장면은 음성이 없다는 이유만으로 삭제하지 마.

구성:
- 실제 영상에 있는 핵심 질문, 강한 반응이나 가장 눈에 띄는 화면으로 시작
- 소개 → 보여주기(개봉·내용물·현장) → 체험 → 평가 → 결론 순서
- 여러 제품·장소·행사는 대상별로 묶고, 서로 다른 대상의 설명과 화면을 섞지 마.
- 실제로 일어난 순서가 이야기의 일부이거나 순서를 바꾸면 발언 의미가 달라지는 경우 원래 순서를 유지
- 마지막은 결론이나 댓글 질문으로 끝내기

자막·표기:
- 자막은 영상에서 실제로 말한 내용 그대로, 한 화면에 짧게 끊어서 달기. 현장음 발언에도 자막 달기.
- 다루는 대상이 처음 나올 때 이름 표시
- 영상 안에서 광고·협찬을 언급하면 화면 상단에 '유료광고 포함'을 처음부터 끝까지 표시

함께 준 대본이나 기획안이 있으면 참고용으로만 써줘. 실제 촬영에서 말한 내용과 단어나 순서가 다를 수 있으니 똑같은 문장을 찾지 말고 같은 뜻의 실제 발화를 찾고, 컷과 자막은 실제로 말한 내용을 기준으로 해줘. 대본에 있는 장면이 원본에 없으면 비슷한 장면으로 대신하지 말고 없다고 알려줘.

실제로 말하지 않은 평가나 결론은 만들지 마. 반응이 불분명하거나 근거가 부족하면 '확인 필요'로 표시하고, 먼저 추천 편집본을 만들어 내가 확인할 수 있게 해줘.

이번 영상 정보 (있는 것만 채우고 나머지는 지워도 됨):
- 영상 주제:
- 첫 장면으로 쓰고 싶은 장면이나 강조 자막:
- 꼭 넣을 장면:
- 촬영하지 않은 장면 (찾지 말 것):
- 현장음을 살릴 구간:
- 광고·협찬 여부:
- 참고 대본:"""

DEFAULT_GUIDELINE_COMMENTARY_OLD = """영화·TV·애니메이션 해석 영상을 심플하게 정리해줘.

- 말 사이의 무음은 모두 빼줘.
- 버벅이거나 말실수한 부분은 빼고, 같은 말을 여러 번 했으면 가장 잘 말한 한 번만 넣어줘.
- 말끝이 흐려지지 않게 문장 끝은 살려줘.
- 말한 순서는 그대로 두고, 길이를 맞추려고 내용을 빼지 마.

실제로 말하지 않은 내용은 만들지 마."""

DEFAULT_GUIDELINE_COMMENTARY = TYPE_GUIDELINES['commentary']
# 화면용: 유형 키 → 기본 지침. 'old'는 예전 기본 지침들(그대로 저장된 프로젝트는 새 지침으로 바꿔 보여준다).
GUIDELINES = {'default': DEFAULT_GUIDELINE, **TYPE_GUIDELINES}
OLD_GUIDELINES = [DEFAULT_GUIDELINE_GENERAL, DEFAULT_GUIDELINE_COMMENTARY_OLD, *OLD_TYPE_GUIDELINES.values()]


def storyboard_guideline(guideline, storyboard):
    """영상 콘티에 '목표 N초'가 있으면 그 길이를 지침 맨 앞에 넣어 우선 적용한다(지침의 길이는 일반 템플릿이라서)."""
    m = re.search(r'목표\s*(?:길이\s*)?(?:는\s*)?(\d{1,3})\s*초', storyboard or '')
    if not m or not 5 <= int(m[1]) <= 600:
        return guideline
    seconds = int(m[1])
    return f'영상 콘티의 목표 길이는 {max(5, int(seconds * .85))}~{seconds}초.\n\n' + guideline


def default_for(style):
    return TYPE_GUIDELINES.get(style, DEFAULT_GUIDELINE)


def is_default_text(text):
    t = (text or '').strip()
    return not t or t in {g.strip() for g in list(TYPE_GUIDELINES.values()) + OLD_GUIDELINES}

# ---------------------------------------------------------------- 영상 유형(5종 + 해석 리뷰)
# 사용자가 설명한 5가지 제작 방식. 값은 시작점이며 지침·프로필이 덮어쓴다.
STYLES = {
    'oneshot': {
        'name': '원테이크 먹방 리뷰', 'target': (45, 60), 'hook': 'speech', 'narration': False,
        'max_silent_visual': 5.0, 'max_shot': None, 'frame': 'auto',
        'order': ['intro', 'opening', 'eating', 'taste', 'conclusion'],
        'note': '촬영 순서를 유지하고 준비·말실수·반복·긴 무음만 줄입니다.'},
    # 먹방 원본(말하면서 먹기) + 따로 찍은 무음 디테일 컷(패키지·단면·늘어남). 원본 발화가 중심.
    'product_mukbang': {
        'name': '제품컷 + 먹방 리뷰', 'target': (45, 60), 'hook': 'visual', 'narration': False,
        'max_silent_visual': 3.0, 'max_shot': 3.0, 'frame': 'auto',
        'order': ['intro', 'packaging', 'crosssection', 'eating', 'taste', 'conclusion'],
        'note': '먹방 원본의 실제 발화를 중심으로, 말하는 제품·특징에 맞는 디테일 컷(1~3초)을 덮습니다.'},
    'cook_mukbang': {
        'name': '조리 짧은 컷 + 먹방 (나레이션 후녹음)', 'target': (55, 75), 'hook': 'visual', 'narration': True,
        'max_silent_visual': 3.0, 'max_shot': 4.0, 'frame': 'auto',
        'order': ['cooking', 'eating', 'taste', 'conclusion'],
        'note': '조리 컷은 짧게, 먹방은 1~2개. 나레이션은 따로 연결합니다.'},
    'recipe': {
        'name': '레시피 (얼굴 후킹 + 조리 + 나레이션)', 'target': (22, 70), 'hook': 'visual', 'narration': True,
        'max_silent_visual': 3.0, 'max_shot': 4.0, 'frame': 'auto',
        'order': ['eating', 'cooking', 'eating'],
        'note': '완성 장면/얼굴 후킹으로 시작하고 조리 컷을 순서대로 잇습니다.'},
    'vlog': {
        # 지침서 '현장·체험형'(김장 완성본 67초): 60~70초 고정, 컷 1~2초, 현장 멘트는 가장 센 한두 마디만, 마지막은 단체 장면.
        'name': '브이로그·현장 체험 (짧은 컷 + 현장 멘트)', 'target': (60, 70), 'hook': 'visual', 'narration': True,
        'max_silent_visual': 2.0, 'max_shot': 2.0, 'frame': 'auto',
        'order': [], 'note': '60~70초 고정. 1~2초 컷을 이어 붙이고, 같은 동작은 한 컷만, 현장 멘트는 가장 센 한두 마디만 남깁니다.'},
    'restaurant': {
        'name': '맛집 리뷰 (짧은 컷 + 먹방 + 나레이션)', 'target': (22, 55), 'hook': 'visual', 'narration': True,
        'max_silent_visual': 3.0, 'max_shot': 4.0, 'frame': 'auto',
        'order': ['packaging', 'cooking', 'eating', 'taste', 'conclusion'],
        'note': '가게·메뉴·음식·먹방 컷 위주. 나레이션은 따로 연결합니다.'},
    # 채널 '이요저장소'(영화·TV·애니 해석) 쇼츠 1개(60초)에서 파악: 얼굴로 말하는 영상 + 작품 장면 겹침, 4구간(12/18/14/16초),
    # 질문형 제목, 마지막에 시청자 질문. 작품 장면 자동 인식은 아직 없어 장면 연결은 직접 합니다.
    'commentary': {
        'name': '영화·TV·애니 해석 리뷰 (말하는 영상 + 작품 장면)', 'target': (45, 65), 'hook': 'speech', 'narration': False,
        'max_silent_visual': 3.0, 'max_shot': None, 'frame': 'auto',
        'order': [], 'note': '심플 편집: 무음 제거 · 버벅인 부분 제거 · 가장 잘 말한 테이크만 · 말끝 보존 · 순서와 길이 그대로. 작품 장면은 직접 연결합니다.'},
    'event': {
        # 행사 브이로그 완성본 1220(tvN 20주년 롯데월드, 20.8초)에서 배운 값: 셀카로 소품 들고 말하는 후킹 → 나레이션 1.25배 →
        # 행사 장면을 나레이션 단어 경계마다 바꿔 덮음. 무음은 0.01초까지, 장면 영상 현장음은 -20dB.
        'name': '행사 브이로그 (셀카 후킹 + 나레이션 + 행사 장면)', 'target': (18, 25), 'hook': 'speech', 'narration': True,
        'max_silent_visual': 2.2, 'max_shot': 2.2, 'frame': 'auto',
        'order': [], 'note': '20초 안팎, 나레이션 약 1.25배. 셀카 후킹 뒤 사람 많은 현장 → 빈 장면 대비, 무음 0.01초, 장면 현장음 -20dB.'},
}

# 유형별 작업 순서(studio/workflows/*.json). settings가 있으면 위 시작값을 덮어쓴다. 사람이 읽는 설명은 docs/워크플로우_*.md.
WORKFLOWS, WORKFLOW_ERRORS = workflow_files.load()
workflow_files.apply_settings(STYLES, WORKFLOWS)

# 업로드한 완성본 6개(2026-10~11월, 21~70초)를 측정한 값. 평균 컷 0.9~1.3초(중앙값 0.8~1.1초), 분당 46~66컷,
# 컷이 가장 길었던 곳은 먹는 장면(최대 7.7초). 자막은 화면 가운데, 흰 글씨+검은 외곽선, 2~5단어씩 끊어 표시.
# 표본이 적어(스타일당 1개 안팎) 시작값으로만 쓰고, 지침·사용자 수정이 우선한다.
# 2026-11 완성본 1116(GS25 신상 5종, 69.4초) 실측: 컷 52개(분당 약 45컷, 평균 1.3초), 후킹 4초 안에 전체샷·포장·한입·단면 4컷,
# 제품별 블록 8~15초(포장 들어 보이기 → 고른 이유 → 개봉·단면 → 한입 → 짧은 반응 여러 개 → 가격 불만 → "N점 드릴게요"),
# 마지막 3초에 1위 제품과 댓글 질문. 대본의 [실제 반응] 자리는 대본에 없는 즉흥 발화로 채워져 있다.
# 원본(35분 28초)과 소리 대조로 확인한 값: 전체 1.4배속, 원본에서 쓴 분량 90초(4.2%), 소리 컷 60개(원본 기준 중앙값 1.3초),
# 첫 4초 후킹은 촬영 맨 앞(70초·113초 지점)에서 가져오고 그 뒤는 전부 촬영 순서 그대로. 한 제품에서 여러 번 말한 구간(예: 86초 분량)에서 11초만 남김.
CHANNEL_STYLE = {'multi_product': {'speed': 1.4, 'source_kept_ratio': 0.042, 'audio_cuts': 60, 'median_source_cut': 1.33, 'order': 'chronological',
                                   'hook_seconds': 4, 'hook_shots': 4, 'block_seconds': (8, 15), 'block_end': 'score',
                                   'outro_seconds': 3, 'total_seconds': 69, 'cuts': 52},
                 # 완성본 61개(2026-07~12, 2160x3840) 실측 중앙값·25~75% 범위. 장면 전환은 화면 변화 0.3 기준.
                 'measured_2026h2': {'videos': 61, 'seconds': 52.8, 'seconds_range': (29.7, 67.3), 'short_seconds': (13, 35), 'long_seconds': (49, 94),
                                     'max_silence': 0.13, 'speech_coverage': 0.98, 'chars_per_second': 9.1, 'longest_shot': 6.6,
                                     'hook_openers': ['아니', '요즘', '~다는데/라는데'], 'outro': 'question to viewers (여러분 ~?)'},
                 'median_cut': 1.0, 'cuts_per_minute': (28, 48), 'loudness_lufs': (-9.3, -8.6),
                 'caption': {'position': 'center', 'words_per_caption': (2, 5), 'font': 'bold white, black outline'},
                 'structure': ['hook(face or food close-up)', 'cooking/unboxing close-ups', 'eating with face', 'verdict/question to camera']}

# 행사 브이로그(STYLES['event']) 편집 값. 완성본 1220 실측: 20.78초, 표지 포함 19컷, 가장 긴 무음 0.115초, -9.8 LUFS.
EVENT_PLAYBACK = 1.25      # 나레이션 배속(1.3배는 무음까지 빼면 너무 빠름, 1.2배로 낸 걸 사용자가 약 1.25배로 당김)
EVENT_PAUSE_KEEP = .05     # 문장 안 쉼을 자를 때 다음 단어 앞에 남기는 여유(약한 첫 자음 'ㄴ' 보호)
EVENT_PAUSE_MIN = .05      # 이보다 긴 문장 안 쉼은 모두 자른다(남는 틈 약 0.01초)
SCENE_AUDIO_VOLUME = .1    # 말 없는 장면 영상의 현장음 -20dB(완전 무음은 어색하다는 피드백)
CHANNEL_STYLE['event_1220'] = {'seconds': 20.78, 'cuts': 19, 'cover_frames': 3, 'playback': 1.25, 'max_silence': 0.115,
                               'loudness_lufs': -9.8, 'hook': 'selfie holding the prop, lip-synced narration, mirrored, skin retouch 50-60%',
                               'after_hook': 'crowded sharp scene then an empty scene', 'pan': 'keep the whole camera turn, speed it up',
                               'scene_audio_db': -20, 'caption': 'spoken wording, <=10 chars, one line, center'}

# 장면 역할 우선순위(한 프레임에 여러 태그가 있을 때)
VISUAL_ROLES = ['eating', 'crosssection', 'cutting', 'opening', 'cooking', 'packaging']
# '음식이 보인다'는 이유만으로 보존하지 않는다 → product_full·closeup·holding·reaction 제외
PROTECT_ROLES = set(VISUAL_ROLES)
ROLE_LABEL = {'eating': '시식', 'crosssection': '단면·내용물', 'cutting': '자르기', 'opening': '개봉',
              'cooking': '조리', 'packaging': '제품·포장'}

# ------------------------------------------------------------------ 지침 해석
KEEP_WORDS = [('packaging', r'포장|제품명|패키지|간판|이름'), ('opening', r'개봉'), ('cutting', r'자르'),
              ('crosssection', r'단면|내용물'), ('eating', r'먹는|먹거나|시식 장면|체험하는|써보'),
              ('taste', r'맛|식감|사용감'), ('price', r'가격'), ('pro', r'장점'), ('con', r'아쉬운|단점'),
              ('conclusion', r'결론|재구매|재방문|추천'), ('cooking', r'조리|만드는')]
DROP_WORDS = [('prep', r'준비|카메라'), ('repeat', r'반복'), ('retake', r'말실수'), ('silence', r'무음|대기')]
ORDER_WORDS = [('intro', r'제품 소개|소개'), ('opening', r'개봉'), ('crosssection', r'내용물|단면'),
               ('eating', r'시식|먹|체험'), ('taste', r'평가'), ('conclusion', r'결론')]
POST_NARRATION = re.compile(r'후\s*나레이션|나레이션\s*후\s*(작업|녹음)|후\s*녹음|나레이션\s*(포함|따로)')
UNSUPPORTED = ['음악', '효과음', '전환 효과', '얼굴 추적', '줌인', '자막 스타일']


SCENE_STOP = {'장면', '화면', '구간', '우선으로', '골라줘', '그대로', '살리고', '자르지', '끝날', '때까지', '현장음', '바로',
              '다음', '넘어가', '각각', '짧게', '없으니', '찾지', '말고', '있는', '보여주는', '나오는', '하는', '이어', '첫', '마지막',
              '있으면', '넣고', '없으면', '건너뛰어', '한마디', '한마디가', '끝나면', '이어서', '전부', '각', '모습', '써'}
PARTICLE = re.compile(r'(으로|에게|에서|까지|부터|이랑|하고|이나|을|를|이|가|은|는|에|의|와|과|로|도|만)$')


def _scene_terms(text):
    terms = []
    for tok in re.findall(r'[가-힣A-Za-z0-9]{2,}', text):
        stem = PARTICLE.sub('', tok)
        if len(stem) >= 2 and stem not in SCENE_STOP and tok not in SCENE_STOP:
            terms.append(stem)
    return list(dict.fromkeys(terms))


def _parse_scene_line(line):
    """'3. 진행자가 … 장면. 현장음을 그대로 살리고 …' 같은 번호 장면 한 줄 → 찾을 장면 요청."""
    m = re.match(r'^(?:(\d+)\s*[.)]|(마지막)\s*[:：])\s*(.+)$', line)
    if not m:
        return None
    body = m[3].strip()
    first = bool(re.match(r'첫\s*장면\s*[:：]', body))
    body = re.sub(r'^첫\s*장면\s*[:：]\s*', '', body)
    absent_part = ' '.join(re.findall(r'([^.,]*?)없으니\s*찾지', body))
    main = re.sub(r'[^.]*?없으니\s*찾지\s*(말고|마\.?)', '', body)
    main = re.sub(r'(자르|삭제하)지\s*마', '', main)
    absent = [k for k, p in KEEP_WORDS if re.search(p, absent_part)]
    roles = [k for k, p in KEEP_WORDS if re.search(p, main) and k not in absent]
    names = [n.strip() for n in re.split(r'[,，]', re.split(r'무대|공연', body)[0]) if n.strip()] if '각각' in body else []
    return {'n': int(m[1]) if m[1] else 999, 'text': body, 'first': first, 'last': bool(m[2]),
            'live': bool(re.search(r'현장음.*(살리|그대로)|끝날\s*때까지\s*자르지', body)),
            'optional': bool(re.search(r'있으면.*(건너뛰|빼)', body)),
            'short': bool(re.search(r'짧게|1\s*~\s*2\s*초', body)),
            'count': max(1, min(6, len(names))) if names else 1,
            'absent': absent, 'roles': roles, 'terms': _scene_terms(main)}


def _parse_caption_line(line, rules):
    """자막·표기 항목 → 별도 표기(고정 문구·강조 자막·이름 표시). 실제 자막은 말한 그대로라 여기서 만들지 않는다."""
    ov = rules.setdefault('overlays', [])
    if m := re.search(r'(상단|하단|가운데|위|아래)[^\']*[\'‘"“]([^\'’"”]{1,30})[\'’"”][^\n]*처음부터\s*끝까지', line):
        ov.append({'kind': 'fixed', 'text': m[2], 'position': m[1]})
    elif m := re.search(r'강조\s*자막\s*[:：]\s*(.+)$', line):
        text = m[1].strip().strip('\'"‘’“”')
        ov.append({'kind': 'emphasis', 'text': text[:14], 'position': '가운데'})
    else:
        for subject, label in re.findall(r'([^,]+?)(?:이|가)?\s*처음\s*나올\s*때\s*[\'‘"“]([^\'’"”]{1,30})[\'’"”]', line):
            ov.append({'kind': 'name', 'text': label, 'subject': _scene_terms(subject), 'position': '상단'})


def assign_scenes(units, rules, hits=None):
    """지시문의 '남길 장면' 순서대로 각 장면에 맞는 구간을 고른다.

    점수: 장면 설명의 단어가 실제 발화에 나오는 정도 + 장면 역할(포장·개봉·시식 등) + 화면 검색(CLIP·OCR) 후보와 겹침.
    '현장음 살리기'는 이어지는 발화까지 끝까지, '짧게'는 말 없는 컷을 2초 이내로, '없으니 찾지 마'는 그 역할을 제외한다.
    반환: (배치된 단위 목록, 경고 목록, 찾은 장면 수)
    """
    hits = hits or {}
    scenes = sorted(rules['scenes'], key=lambda s: (0 if s['first'] else 2 if s['last'] else 1, s['n']))
    used, out, warn, found = set(), [], [], 0
    for k, sc in enumerate(scenes):
        idx = rules['scenes'].index(sc)
        scored = []
        for u in units:
            if id(u) in used or u['kind'] == 'whole':
                continue
            roles = set(u['visual_roles'] if u['kind'] == 'speech' else [u['role']]) | set(u['labels'])
            if roles & set(sc['absent']):
                continue
            text = canonical_ko(u.get('text', '') + ' ' + ((u.get('product') or {}).get('name') or ''))
            hit_terms = sum(t in text or (len(t) >= 3 and t[:-1] in text) for t in sc['terms'])
            s = min(1., hit_terms / min(4, len(sc['terms']))) if sc['terms'] else 0
            s += .8 if roles & set(sc['roles']) else 0
            for h in hits.get(idx, []):
                if h['asset_id'] == u['asset_id'] and h['start'] < u['end'] and h['end'] > u['start']:
                    s = max(s, s + (1.2 if h.get('exact') else .5))
            if sc['live'] and u['kind'] != 'speech':
                s -= .5
            if s >= .5:
                scored.append((s, u))
        scored.sort(key=lambda x: -x[0])
        picked = []
        for s, u in scored:
            if all(abs(u['start'] - p['start']) >= 10 or u['asset_id'] != p['asset_id'] for p in picked):
                picked.append(u)
            if len(picked) == sc['count']:
                break
        if not picked:
            if not sc['optional']:
                warn.append(f'남길 장면 {sc["n"] if sc["n"] < 999 else "마지막"}: "{sc["text"][:40]}" 에 맞는 구간을 찾지 못했어요. 비슷한 장면으로 대신하지 않았어요.')
            continue
        found += 1
        if sc['live']:
            # 현장 멘트는 끝날 때까지: 바로 이어지는 발화를 함께 넣는다.
            u = picked[0]
            for v in sorted((x for x in units if x['asset_id'] == u['asset_id'] and x['kind'] == 'speech' and x['start'] >= u['end'] - .01), key=lambda x: x['start'])[:3]:
                if v['start'] - max(p['end'] for p in picked) < .8 and id(v) not in used and v not in picked:
                    picked.append(v)
                else:
                    break
        for u in sorted(picked, key=lambda x: (x['asset_id'], x['start'])):
            used.add(id(u))
            if (sc['short'] or sc['count'] > 1) and u['kind'] != 'speech' and u['end'] - u['start'] > (2. if sc['short'] else 3.):
                u = {**u, 'end': u['start'] + (2. if sc['short'] else 3.)}
            out.append({**u, 'scene': sc['n']})
    return out, warn, found


def canonical_ko(text):
    return re.sub(r'[^가-힣A-Za-z0-9]', '', text or '')


def overlay_items(overlays, clips):
    """표기(고정 문구·강조 자막·이름 표시)를 현재 타임라인 시간으로 바꾼다. 편집을 고쳐도 원본 위치 기준으로 다시 계산된다."""
    pos, starts = 0., []
    for c in clips:
        starts.append(pos)
        pos += c['end'] - c['start']
    items = []
    for o in overlays or []:
        if o['kind'] == 'fixed':
            items.append({'text': o['text'], 'start': 0., 'end': pos})
            continue
        for c, t0 in zip(clips, starts):
            a = o.get('anchor')
            if a and c['asset_id'] == a['asset_id'] and c['start'] - .01 <= a['src'] < c['end']:
                t = t0 + max(0., a['src'] - c['start'])
                items.append({'text': o['text'], 'start': t, 'end': min(pos, t + (2.5 if o['kind'] == 'emphasis' else 2.))})
                break
    return sorted(items, key=lambda i: i['start'])


def parse_guideline(text, style='oneshot'):
    """지침 문장 → 구조화 규칙. 해석하지 못한 항목은 `unapplied`에 남긴다."""
    base = STYLES.get(style, STYLES['oneshot'])
    text = text or ''
    rules = {'style': style, 'target': tuple(base['target']), 'keep': set(), 'drop': set(), 'order': [],
             'hook': base['hook'], 'protect_silent': True, 'group_products': False,
             'keep_context': True, 'fast': False, 'frame': base['frame'], 'applied': [], 'unapplied': []}
    section = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        head = re.match(r'^(남길 장면|줄일 부분|구성|자막\s*·?\s*표기)\s*(\([^)]*\))?\s*:', line)
        if head:
            section = {'남길 장면': 'keep', '줄일 부분': 'drop', '구성': 'order'}.get(head[1], 'caption')
            continue
        if section == 'caption':
            _parse_caption_line(line, rules)
            continue
        if section == 'keep' and (scene := _parse_scene_line(line)):
            rules.setdefault('scenes', []).append(scene)
            rules['keep'] |= set(scene['roles'])
            continue
        if re.search(r'삭제하지\s*마', line):
            # '단, 단면·개봉·시식은 … 삭제하지 마' 줄은 줄일 부분이 아니라 보존 목록이다.
            rules['keep'] |= {k for k, p in KEEP_WORDS + [('eating', r'시식|체험')] if re.search(p, line)}
            continue
        if section == 'keep':
            rules['keep'] |= {k for k, p in KEEP_WORDS if re.search(p, line)}
        elif section == 'drop':
            rules['drop'] |= {k for k, p in DROP_WORDS if re.search(p, line)}
        elif section == 'order' and '→' in line:
            order = [k for part in re.split(r'→', line.split(':')[-1] if ':' in line else line)
                     for k, p in ORDER_WORDS if re.search(p, part)]
            rules['order'] = list(dict.fromkeys(order))
    m = re.search(r'(\d+)\s*[~\-–]\s*(\d+)\s*초', text)
    if m and int(m[1]) < int(m[2]):
        rules['target'] = (int(m[1]), int(m[2]))
        rules['applied'].append(f'목표 길이 {m[1]}~{m[2]}초')
    elif (m := re.search(r'(\d+)\s*초', text)) and 5 <= int(m[1]) <= 600:
        rules['target'] = (max(5, int(int(m[1]) * .85)), int(m[1]))
        rules['applied'].append(f'목표 길이 약 {m[1]}초')
    if re.search(r'(핵심 질문|핵심 평가|질문이나 평가).*시작|평가로 시작', text):
        rules['hook'] = 'speech'
        rules['applied'].append('실제 발화의 핵심 질문·평가로 시작')
    if re.search(r'제품별|대상별', text):
        rules['group_products'] = True
        rules['applied'].append('제품별로 묶기')
    if re.search(r'음성이 없다는 이유만으로\s*삭제하지|무음.*삭제하지', text):
        rules['applied'].append('음성 없는 개봉·단면·시식·제품 장면 보존')
    if re.search(r'빠르|템포|타이트', text):
        rules['fast'] = True
        rules['applied'].append('빠른 템포(말 앞뒤 여유 축소)')
    if '흐린 배경' in text:
        rules['frame'] = 'blur'
        rules['applied'].append('9:16 흐린 배경 채우기')
    elif re.search(r'중앙\s*크롭|화면\s*채우기', text):
        rules['frame'] = 'fill'
        rules['applied'].append('9:16 중앙 크롭')
    # '제품 클로즈업'은 보존할 장면이지 화면 확대 지시가 아니다(이전 버전 오판 수정).
    if not rules['keep']:
        rules['keep'] = {k for k, _ in KEEP_WORDS}
    # 영상 유형이 필요로 하는 장면 역할은 지침에 없어도 기본 보존(예: 레시피의 조리 컷)
    rules['keep'] |= {r for r in base['order'] if r in PROTECT_ROLES}
    if not rules['drop']:
        rules['drop'] = {k for k, _ in DROP_WORDS}
    if rules['order']:
        rules['applied'].append('구성 순서 ' + ' → '.join(rules['order']))
    for word in UNSUPPORTED:
        if word in text:
            rules['unapplied'].append(f'{word}: 자동 적용하지 않음')
    if rules.get('scenes'):
        rules['applied'].append(f'남길 장면 {len(rules["scenes"])}개를 지시문 순서대로 배치')
        rules['hook'] = 'none'   # 첫 장면은 지시문이 정한다
    if rules.get('overlays'):
        rules['applied'].append('자막·표기 ' + ' · '.join(o['text'] for o in rules['overlays']) + ' (별도 표기 SRT)')
    rules['applied'] += ['준비·재촬영·반복·긴 무음 줄이기', '문장 끝 보존(말끝 여유 0.2~0.35초)']
    # 먹방·시식형에서만 쓰는 연출(완성본 1116에서 배운 것). 해석·브이로그 영상에는 적용하지 않는다.
    if style == 'commentary':
        # 해석 영상은 단순하게: 무음 제거 · 버벅인 부분 빼고 가장 잘 말한 테이크만 · 말끝 보존 · 순서와 길이는 그대로.
        rules.update(tight=True, no_trim=True, hook='none', protect_silent=False)
        rules['applied'] = [a for a in rules['applied'] if not a.startswith('목표 길이')]
        rules['applied'] += ['문장 사이·문장 안의 무음 제거', '여러 번 말한 문장은 가장 잘 말한 한 번만', '말한 순서 그대로 · 길이 맞추려고 빼지 않음']
    if style == 'event':
        # 행사 브이로그(완성본 1220): 나레이션 문장 사이·안의 쉼을 거의 다 빼고, 장면 영상 현장음은 -20dB로 깐다.
        rules.update(tight=True, event=True)
        rules['applied'] += ['문장 사이·문장 안 쉼을 0.01초까지 줄임(단어 첫 자음은 살림)', f'말 없는 장면은 현장음 {round(20 * math.log10(SCENE_AUDIO_VOLUME))}dB + 노이즈 제거']
    food = style in ('oneshot', 'product_mukbang', 'cook_mukbang', 'restaurant')
    rules['bites'] = food   # 먹방: 먹는 화면 위에 바로 뒤 소감 목소리를 깐다(시식 나레이션)
    # 목표 길이는 '완성본(배속 후)' 길이다. 사용자는 캡컷에서 배속을 건다(완성본 1123: 1.3배속, 1116: 1.4배속).
    # 그래서 원본에서 남길 분량 = 목표 × 배속. 이전엔 배속 전 길이로 맞춰 맛 평가 문장이 너무 많이 빠졌다(1123 대비 6문장).
    m = re.search(r'(\d(?:\.\d+)?)\s*배(?:속)?', text)
    rules['playback'] = float(m[1]) if m and 1 <= float(m[1]) <= 2 else (1.0 if re.search(r'배속\s*(없|안|하지)', text) else EVENT_PLAYBACK if style == 'event' else 1.3 if food else 1.0)
    if rules['playback'] != 1:
        rules['applied'].append(f'목표 길이는 {rules["playback"]:g}배속 후 기준 · 원본 분량 {rules["target"][0] * rules["playback"]:.0f}~{rules["target"][1] * rules["playback"]:.0f}초 남김(배속은 캡컷에서)')
    rules['overlay_eating'] = food and not re.search(r'평가\s*소리.*얹지\s*마|화면\s*바꾸지\s*마', text)
    rules['hook_montage'] = (food or style == 'recipe') and not re.search(r'몽타주\s*(빼|없이|쓰지)', text)
    # 첫 후킹 나레이션을 캡컷에서 따로 녹음하는 영상(사용자 편집본 1123: 첫 10초 = 후녹음 나레이션 + 제품 모아 보여 주기 컷).
    # 영상마다 다르므로 프로젝트 이름이나 지침에 '후 나레이션'이 적혀 있을 때만 그 자리를 비워 둔다.
    # 사용자 규칙(2026-11-23): 말할 때는 무조건 얼굴(화면을 바라보는 모습). 다른 화면 위 나레이션은 먹을 때만.
    rules['face_talk'] = not re.search(r'(설명|말|발화).{0,12}(디테일|제품\s*컷|B\s*롤).{0,8}(얹|깔|넣)', text)
    if rules['face_talk']:
        rules['applied'].append('말할 때는 얼굴 화면 그대로 · 먹는 화면 위에만 소감 나레이션')
    rules['no_silence'] = not re.search(r'(무음|쉼)\s*(은|을|는)?\s*(유지|남겨|살려)', text)
    if rules['no_silence']:
        rules['applied'].append('첫 나레이션 자리 말고는 무음 삭제(말끝은 소리가 잦아드는 곳까지)')
    rules['post_narration'] = bool(POST_NARRATION.search(text)) and not re.search(r'후\s*나레이션\s*(없|안|빼|제외)', text)
    if rules['post_narration']:
        rules['applied'].append('첫 부분에 후 나레이션(캡컷 녹음) 자리: 제품 모아 보여 주기·상자·단면 컷 약 10초')
    if rules['overlay_eating']:
        rules['applied'].append('맛 평가 소리 위에 직전의 먹는·단면 화면 얹기')
    if rules['hook_montage']:
        rules['applied'].append('후킹 멘트 아래 제품 장면 빠른 컷(0.28초씩)')
    # 귀멸의칼날 5종(2026-12-21~22) 피드백으로 정한 방식. 지침에 이 문장이 있을 때만 켠다(예전 지침은 예전 방식 그대로).
    if food and re.search(r'소리만\s*떼어.{0,20}깔지\s*마|말하는\s*(원래\s*)?장면\s*그대로', text):
        # '생각보다 안 뻑뻑하고요'를 단면 위에 깔았더니 '오디오 추출하지 말고 뒤에 말하는 장면에 넣어줘'
        rules.update(talk_on_own_shot=True, overlay_eating=False)
        rules['applied'] = [a for a in rules['applied'] if a not in ('맛 평가 소리 위에 직전의 먹는·단면 화면 얹기', '말할 때는 얼굴 화면 그대로 · 먹는 화면 위에만 소감 나레이션')]
        rules['applied'].append('대사는 말하는 원래 장면 그대로(먹는·단면·디테일 화면을 얹지 않음)')
    if food and re.search(r'반쪽.{0,12}(다|통째로)|먹방.{0,8}통째로|첫\s*입부터\s*마지막\s*입', text):
        rules['whole_bite'] = True   # '먹방 장면이 아예 사라졌는데' → '더 길게' → '반쪽 다 먹는 장면 걍 다 넣어줘'
        rules['applied'].append('말없이 먹는 구간은 첫 입부터 마지막 입까지 통째로(씹는 소리 그대로, 목표 길이 계산에서 뺌)')
    if food and re.search(r'두\s*쪽.{0,8}겹|겹친\s*단면', text):
        # '빵 겹친 모습 더 길게, 빵마다' → '완전 정지 화면 넣으면 어떡해': 살짝 움직이는 원래 장면을 완성본 기준 2초
        rules['hold_crosssection'] = round(HOLD_SECONDS * rules['playback'], 2)
        rules['applied'].append(f'두 쪽 겹친 단면은 원래 장면 {rules["hold_crosssection"]:g}초(배속 뒤 약 {HOLD_SECONDS:g}초)')
    if re.search(r'(뜯는|개봉)\s*장면.{0,10}(넣지\s*마|빼)', text):
        rules['keep'].discard('opening')   # '빵봉지 들고 말하는 장면 그대로 넣어줘 뜯는 장면 넣지마'
        rules['applied'].append('봉지 뜯는(개봉) 장면 빼기')
    if (m := re.search(r'문장\s*(과\s*문장\s*)?사이.{0,12}?(0\.\d+)\s*초', text)) and float(m[2]) < .1:
        rules['sentence_gap'] = float(m[2])   # '말사이 공백도 0.01초로 해줘 단어는 괜찮은데 문장 끊을때!!'
        rules['applied'] = [a for a in rules['applied'] if not a.startswith('문장 끝 보존(')]
        rules['applied'].append(f'문장 사이 쉼 {m[2]}초(문장 안 단어 사이는 그대로)')
    if (m := re.search(r'전체에\s*(한\s*번만?\s*)?(\d(?:\.\d+)?)\s*배', text)) and 1 < float(m[2]) <= 2:
        rules['output_speed'] = rules['playback'] = float(m[2])   # 컷마다 배속하면 짧은 컷이 기계음 → 완성본에 한 번
        rules['applied'] = [a.replace('(배속은 캡컷에서)', '') for a in rules['applied']]
        rules['applied'].append(f'완성본 전체에 {m[2]}배속 한 번(최종 속도에 넣음)')
    if food and re.search(r'평가.{0,20}(아래|밑|위).{0,30}(먹는|한입)\s*(컷|화면).{0,12}(깔|얹)(?!지)', text):
        # 귀멸의칼날 5종 최종본(2026-12-23, 사용자가 캡컷에서 직접 완성): 말없이 먹는 장면을 따로 두지 않고, 맛 평가 소리 아래에
        # 겹친 단면 → 먹는 컷들을 촬영 순서대로 깔았다. 점수·총평·이름은 말하는 원래 장면. 282초 → 56초.
        dropped = ('대사는 말하는 원래 장면 그대로(먹는·단면·디테일 화면을 얹지 않음)', '맛 평가 소리 위에 직전의 먹는·단면 화면 얹기')
        rules['applied'] = [a for a in rules['applied'] if a not in dropped and not a.startswith(('말없이 먹는 구간은', '두 쪽 겹친 단면은'))]
        rules.update(bite_bed=True, talk_on_own_shot=False, whole_bite=False, overlay_eating=False,
                     hold_crosssection=round(BED_HOLD * rules['playback'], 2))
        rules['applied'].append(f'맛 평가 소리 아래에 겹친 단면 {BED_HOLD:g}초 → 먹는 컷을 촬영 순서대로(완성본 약 {BED_SHOT:g}초마다) 깔기 · 이름·점수·총평은 얼굴')
    if re.search(r'좌우\s*반전[^:\n]*:\s*(예|네|응|해|ㅇㅇ)|좌우\s*반전\s*(해\s*줘|적용)', text):
        rules['flip'] = True   # 셀카로 찍어 포장지 글씨가 거꾸로 보이는 원본(1116·귀멸의칼날 5종 완성본 모두 좌우반전)
        rules['applied'].append('화면 좌우반전(거꾸로 찍힌 포장지 글씨 바로잡기)')
    return rules


# ------------------------------------------------------------ 발화 분석(규칙)
def norm(text):
    return ''.join(c for c in str(text).lower() if c.isalnum())


def critical_equal(a, b):
    """숫자·부정이 다르면 같은 주장으로 보지 않는다."""
    return (re.findall(r'\d+', a) == re.findall(r'\d+', b)
            and all((t in a) == (t in b) for t in ['못', '않', '없', '아니', '안']))


TASTE = r'맛있|맛없|맛이|달[아고다콤]|달달|짜[다요서고]|짭|싱거|고소|느끼|매콤|맵[다고지]|쫄깃|바삭|촉촉|부드럽|쫀득|눅눅|퍽퍽|꾸덕|진하|담백|새콤|쓰[다고]|비리|단짠|풍미|식감|향이|냄새'
CLASSIFIERS = [
    # 제품별 마무리 점수("8점 드릴게요"): 실제 완성본(1116)에서 제품마다 이 한마디로 끝난다 → 길이를 줄여도 남긴다.
    ('score', r'(\d+|[한두세네]|다섯|여섯|일곱|여덟|아홉|열|[일이삼사오육칠팔구십])\s*점\s*(드릴|줄게|줄\s*게|드려|드립|입니다|이에요|정도|만점)|\d+\s*점[.!…~]*\s*$|점\s*만점'),
    ('repurchase', r'재구매|다시\s*(사|먹|만들)|또\s*(사|먹|만들)|사\s*먹고\s*싶|사먹을|만들어\s*먹을'),
    ('conclusion', r'결론|총평|한\s*줄\s*평|추천(해|드|합)|비추|살\s*만|사\s*볼\s*만|돈\s*아깝|아깝지'),
    ('price', r'\d[\d,]*\s*원|가격|가성비|천\s*원|만\s*원|할인|행사|1\s*\+\s*1|2\s*\+\s*1'),
    ('taste', TASTE),
    ('con', r'아쉽|아쉬운|아쉬워|아쉬웠|단점|별로|부족|비싸|적어|양이\s*적|작아|실망'),
    ('pro', r'장점|좋[네은았아]|괜찮|만족|넉넉|푸짐|가득'),
    ('conclusion', r'여러분은?.*(보셨|생각|어떠|어땠|궁금)|(어떻게|어떤)\s*(보|느끼|생각)'),   # 시청자에게 묻는 마무리 질문
    ('conclusion', r'제일\s*맛있었|가장\s*맛있었|(제일|가장)\s*(좋았|맛있는)|1\s*위|원\s*픽|최애'),          # 여러 제품 중 고른 결론   # 시청자에게 묻는 마무리 질문
    ('question', r'\?|까요|나요|할까|일까|인가요|궁금|왜\s'),
    ('cooking', r'넣[고어은]|붓|돌려|돌리|섞|끓|굽|볶|올려|올리|자르|뿌리|익히|부수|전자레인지|\d+\s*분'),
    ('intro', r'오늘은|이번에|소개|신상|편의점|출시|나왔|새로\s*나|이\s*제품|제품은'),
    # 제품을 들고 설명하는 말(순서·구성·재료)과 다른 제품과의 비교. 1122 원본에서 이 말이 전부 빠져 먹방만 남았다.
    ('describe', r'^\s*(먼저|첫\s*번째|두\s*번째|세\s*번째|다음(은|으로)|마지막(은|으로))|부터는|들어[가갔있간]|코팅|필링|토핑|시럽|크림이|칩이|인데\s*$|인데요?\s*$'),
    ('compare', r'비하면|비해서?|보다(는|도)?\s|비교|차이|똑같|다르|달라'),
]
MISTAKE = re.compile(r'(다시\s*(할게|해볼게|갈게|찍)|잠깐|엔지|NG|아\s*잘못|컷|레디|카메라|촬영\s*(시작|준비)|녹화)', re.I)


def classify(text):
    """문장 분류. 평가 극성은 판단하지 않고, 부정·숫자 표시만 남긴다."""
    labels = [name for name, pattern in CLASSIFIERS if re.search(pattern, text)]
    negated = bool(re.search(r'(?<![가-힣])안\s*[가-힣]|못|않|없|아니|별로', text))
    complete = bool(re.search(r'(다|요|죠|까|네|해|임|음|니다|[.?!。…])\s*$', text.strip()))
    return {'labels': labels, 'negated': negated, 'complete': complete,
            'numbers': re.findall(r'\d[\d,]*', text),
            'mistake': bool(MISTAKE.search(text)), 'texture': bool(re.search(r'쫄깃|바삭|촉촉|부드럽|쫀득|눅눅|퍽퍽|꾸덕|식감', text))}


def split_restarts(bucket):
    """같은 문장 안에서 앞부분을 다시 말한 경우(말실수 재시도)를 둘로 나눈다.

    예: "이거 식감이 쫄깃 이거 식감이 쫄깃하고 촉촉해서" → ["이거 식감이 쫄깃", "이거 식감이 쫄깃하고 촉촉해서"]
    앞 조각이 뒤 조각의 시작과 같아야 하며 4글자 이상일 때만 나눈다.
    """
    for i in range(2, len(bucket) - 1):
        head = norm(''.join(w['text'] for w in bucket[:i]))
        tail = norm(''.join(w['text'] for w in bucket[i:]))
        if len(head) >= 4 and len(tail) >= len(head) and tail.startswith(head):   # 같은 말을 통째로 두 번 한 경우도
            return [bucket[:i]] + split_restarts(bucket[i:])
    return [list(bucket)]


FILLER = re.compile(r'^(음+|어+|으+|아+|그+|저+|엄+|흠+)[.,…~]*$')


def take_quality(part):
    """한 번 말한 문장(테이크)이 얼마나 또렷한지 점수화(0~1 근처). 내용의 좋고 나쁨은 평가하지 않는다.

    음성 인식 신뢰도(발음이 뭉개지면 낮아짐), 가장 낮은 단어, 군말·같은 단어 연속 반복(더듬음),
    문장 중간의 긴 멈춤, 말 속도가 정상 범위를 벗어난 정도를 본다.
    """
    confs = [float(w.get('confidence', 0)) for w in part] or [0.]
    tokens = [norm(w['text']) for w in part]
    fillers = sum(1 for w in part if FILLER.match(w['text'].strip()))
    stutters = sum(1 for a, b in zip(tokens, tokens[1:]) if a and a == b)
    gaps = sum(1 for a, b in zip(part, part[1:]) if float(b['start']) - float(a['end']) > .45)
    seconds = max(.2, float(part[-1]['end']) - float(part[0]['start']))
    rate = len(norm(''.join(w['text'] for w in part))) / seconds
    rate_penalty = .0 if 3. <= rate <= 10. else min(.2, abs(rate - (3. if rate < 3. else 10.)) * .03)
    score = .55 * (sum(confs) / len(confs)) + .25 * min(confs) - .08 * fillers - .08 * stutters - .05 * gaps - rate_penalty
    notes = []
    if fillers:
        notes.append(f'군말 {fillers}')
    if stutters:
        notes.append(f'더듬음 {stutters}')
    if gaps:
        notes.append(f'문장 중 멈춤 {gaps}')
    if min(confs) < .5:
        notes.append('뭉개진 발음 의심')
    return round(score, 3), notes


JOIN_REACH = 7.   # 문장이 안 끝난 채 멈췄다가 이만큼 안에 다시 이어 말하면 한 문장으로 본다


def _unfinished(part):
    """'속에', '이렇게', '우유랑'처럼 끝맺지 않고 멈춘 말."""
    last = part[-1]['text'].strip()
    return not re.search(r'[.?!。…]$', last) and (norm(last)[-1:] not in ENDINGS or last.endswith(','))


def _same_word(a, b):
    a, b = norm(a), norm(b)
    return bool(a and b) and (a == b or (min(len(a), len(b)) >= 3 and difflib.SequenceMatcher(None, a, b).ratio() >= .7))


def drop_said_twice(part):
    """한 문장 안에서 바로 되풀이한 말('먼저 제니츠 먼저 제니츠 커스터드')은 뒤의 것만 남긴다. (남은 단어, 뺀 시간들)"""
    part, skips, i = list(part), [], 0
    while i < len(part):
        for n in (4, 3, 2):
            j = next((j for j in range(i + n, min(i + 6, len(part) - n + 1))
                      if all(_same_word(part[i + k]['text'], part[j + k]['text']) for k in range(n))), None)
            if j is not None:
                skips.append((float(part[i]['start']), float(part[j]['start'])))
                del part[i:j]
                break
        else:
            i += 1
    return part, skips


def split_unmarked(part):
    """인식기가 마침표를 빠뜨린 두 문장('…맛있는 것 같아요 저는 …')을 나눈다. 나눠야 다시 말한 앞 문장을 뺄 수 있다."""
    out, bucket = [], []
    for n, w in enumerate(part):
        bucket.append(w)
        if len(bucket) >= 2 and len(part) - n - 1 >= 2 and re.search(r'(요|니다)$', norm(w['text'])):
            out.append(bucket)
            bucket = []
    return out + ([bucket] if bucket else [])


def join_unfinished(parts, reach=JOIN_REACH):
    """쉬었다가 이어 말한 문장을 붙인다. 이어 말하며 되풀이한 단어('와 제가 / 제가 편의점')는 앞의 것을 뺀다.

    귀멸의칼날 5종을 실제로 돌려 보니 '속에', '일단', '와 제가'가 따로 떨어져, 뒷말은 빠지고 조각만 남거나 '우유랑 / 먹으면
    잘 어울릴 것 같아요'의 반쪽이 사라졌다. 이을 말이 없는 한두 단어 조각은 버린다.
    """
    out, skips = [], []
    for part in parts:
        if out and _unfinished(out[-1]) and float(part[0]['start']) - float(out[-1][-1]['end']) <= reach:
            head = out[-1]
            while head and _same_word(head[-1]['text'], part[0]['text']):
                skips.append((float(head[-1]['start']), float(part[0]['start'])))
                head = head[:-1]
            out[-1] = head + part
        else:
            out.append(part)
    done = []
    for p in out:
        p, twice = drop_said_twice(p)
        skips += twice
        lone = len(p) == 1 and not re.search(r'([.?!。…]|요|다)$', p[0]['text'].strip())   # '이렇게'
        if not lone and not (len(p) <= 2 and _unfinished(p)):
            done.append(p)
    return done, skips


def retime_heads(words, bursts):
    """구간별로 따로 받아 적은 글자(burst_words)로 문장 첫 단어의 시각을 바로잡는다. (단어, 앞에 붙었던 빈 시간들)

    전체 인식은 다시 말한 문장의 첫 단어를 앞 시도 자리에 적는다: '오직'이 252.8초, 실제 말은 255.8초. '9점'은 504.8초에
    적혔지만 실제는 505.4초. 그대로 쓰면 말 앞에 빈 소리가 2초 붙는다.
    """
    words, skips = [dict(w) for w in words], []
    for heard in bursts.values():
        if len(heard) < 2:
            continue
        a, b, text = float(heard[0][0]), float(heard[-1][1]), norm(''.join(w[2] for w in heard))
        best = None
        for i in range(len(words)):
            if not a - 3.5 <= words[i]['start'] <= a + .5:
                continue
            for j in range(i + 1, min(len(words), i + len(heard) + 3)):
                if words[j]['end'] > b + 1:
                    break
                r = difflib.SequenceMatcher(None, text, norm(''.join(w['text'] for w in words[i:j + 1])), autojunk=False).ratio()
                if r >= .8 and (best is None or r > best[0]):
                    best = (r, i)
        if best and a - words[best[1]]['start'] > .25:
            i = best[1]
            if not _same_word(words[i]['text'], heard[0][2]) or words[i + 1]['start'] <= a + .05:
                continue
            skips.append((max(words[i]['start'] - 2, words[i - 1]['end'] if i else 0.), a + .1))   # 따로 받아 적을 때 앞에 0.1초를 붙여 들었다
            words[i].update(start=a, end=min(words[i + 1]['start'], max(float(heard[0][1]), a + .05)))
    return words, skips


def split_sentences(words, duration, gap=.7, longest=12., join=False, bursts=None):
    """단어(시간 포함) → 문장. 문장 경계는 구두점·무음 간격. 말 도중 재시작도 분리. join: 멈췄다 이어 말한 문장을 붙인다."""
    parts, bucket, early = [], [], []
    if join and bursts:
        words, early = retime_heads(words, bursts)

    def flush():
        if bucket:
            parts.extend(p for p in split_restarts(bucket) if norm(''.join(w['text'] for w in p)))
            bucket.clear()
    for word in words:
        if bucket and (word['start'] - bucket[-1]['end'] > gap or word['end'] - bucket[0]['start'] > longest):
            flush()
        bucket.append(word)
        if re.search(r'[.?!。…]$', word['text'].strip()):
            flush()
    flush()
    result, skips = [], []
    if join:
        parts, skips = join_unfinished([q for p in parts for q in split_unmarked(p)])
        skips += early
    for part in parts:
        text = ''.join(w['text'] for w in part).strip()
        conf = sum(float(w.get('confidence', 0)) for w in part) / len(part)
        pauses = [(float(a['end']), float(b['start'])) for a, b in zip(part, part[1:]) if b['start'] - a['end'] > .3]
        result.append({'start': float(part[0]['start']), 'end': min(float(duration), float(part[-1]['end'])),
                       'text': text, 'confidence': round(conf, 3), 'pauses': pauses,
                       'word_times': [(float(w['start']), float(w['end'])) for w in part], **dict(zip(('quality', 'quality_notes'), take_quality(part))),
                       **classify(text)})
        if skips:   # 뺀 말의 소리도 빠지게(목소리 구간으로 시작·쉼을 다시 잡을 때 되살아나지 않게)
            result[-1]['skips'] = [(a, b) for a, b in skips if b > result[-1]['start'] - 2 and a < result[-1]['end']]
    return result


def mark_redundant(sentences):
    """말실수 뒤 재시도·반복 설명을 찾아 앞쪽(실패한) 문장에 `drop`을 표시한다.

    - 재시도: 뒤 문장과 유사(≥0.6)하고 앞 문장이 미완성이거나 더 짧음 → 앞 문장 삭제 후보
    - 반복: 거의 같은(≥0.85) 두 완성 문장 → 신뢰도×길이가 낮은 쪽 삭제 후보
    - 숫자·부정이 다르면 다른 주장이므로 둘 다 남기고 '확인 필요'
    """
    for i, a in enumerate(sentences):
        a.setdefault('drop', None)
        a.setdefault('review', [])
    parent = list(range(len(sentences)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    texts = [norm(x['text']) for x in sentences]
    for i, a in enumerate(sentences):
        na = texts[i]
        if a['mistake'] and i + 1 < len(sentences) and sentences[i + 1]['start'] - a['end'] < 10 and len(na) <= 25:
            a['drop'] = a['drop'] or ('retake', '말실수·촬영 지시 후 다시 말한 부분')
            continue
        for j in range(i + 1, min(len(sentences), i + 7)):
            b = sentences[j]
            if b['start'] - a['end'] > 20:
                break
            nb = texts[j]
            if len(na) < 4 or len(nb) < 4:
                continue
            if min(len(na), len(nb)) < 6 and not (nb.startswith(na) or na.startswith(nb)):
                continue   # "소금우유" 같은 짧은 조각은 앞부분이 같을 때만 재시도로 본다(이어서 한 설명이 빠지지 않게)
            sim = difflib.SequenceMatcher(None, na, nb, autojunk=False).ratio()
            if nb.startswith(na) or na.startswith(nb):
                sim = max(sim, .9)  # 한쪽이 다른 쪽의 시작 부분 = 같은 말을 이어서 다시 말함
            if sim < .6:
                continue
            if not critical_equal(na, nb):
                for x in (a, b):
                    x['review'].append('비슷한 두 문장의 숫자·부정 표현이 달라 반복으로 처리하지 않았어요')
                continue
            parent[find(j)] = find(i)
    groups = {}
    for i in range(len(sentences)):
        groups.setdefault(find(i), []).append(i)
    for members in groups.values():
        if len(members) < 2:
            continue
        longest = max(len(texts[i]) for i in members)
        # 후보: 완성된 문장이고 가장 긴 테이크의 75% 이상(중간에 끊긴 시도는 후보에서 제외)
        pool = [i for i in members if sentences[i]['complete'] and len(texts[i]) >= longest * .75 and not sentences[i]['drop']]
        pool = pool or [max(members, key=lambda i: len(texts[i]))]
        best = max(pool, key=lambda i: (sentences[i].get('quality', sentences[i]['confidence']), sentences[i]['confidence'], i))
        sentences[best]['takes'] = len(members)
        sentences[best]['review'] = [r for r in sentences[best]['review'] if '반복' not in r]
        for i in members:
            if i == best or sentences[i]['drop']:
                continue
            x = sentences[i]
            fragment = not x['complete'] or len(texts[i]) < longest * .75
            if fragment:
                x['drop'] = ('retake', '앞부분이 미완성이고 뒤에서 다시 말함(말실수 재시도)')
            else:
                notes = sentences[best].get('quality_notes') or []
                x['drop'] = ('repeat', f'같은 문장을 {len(members)}번 말함 · 가장 또렷한 테이크를 남김'
                                       + (f' (남긴 테이크: {", ".join(notes)})' if notes else ''))
    return sentences


# ----------------------------------------------------------- 장면(프레임) 분석
def frame_role(row):
    tags = row.get('tags') or {}
    for role in VISUAL_ROLES:
        if role in tags or (role == 'crosssection' and 'cream' in tags):
            return role
    return None


def build_shots(frames, merge_gap=2.5):
    """프레임 기록 → 같은 역할이 이어지는 장면(shot) 목록. 무음 구간도 포함."""
    shots = []
    for row in sorted(frames, key=lambda r: r['start']):
        role = frame_role(row)
        if not role:
            continue
        last = shots[-1] if shots else None
        if last and last['role'] == role and row['start'] - last['end'] <= merge_gap and row['shot'] - last['shot_last'] <= 1:
            last['end'] = max(last['end'], row['end'])
            last['shot_last'] = row['shot']
            last['frames'].append(row['id'])
        else:
            shots.append({'role': role, 'start': row['start'], 'end': row['end'], 'shot_first': row['shot'],
                          'shot_last': row['shot'], 'frames': [row['id']]})
    return shots


def product_for(frames_in_range, evidence, asset_id):
    """범위 안 제품 근거 → (이름, 근거 종류, 상태). 연속성만 있으면 '확인 필요'."""
    best = None
    for row in frames_in_range:
        for item in evidence.get((asset_id, row['id']), []):
            rank = {'confirmed': 3, 'candidate': 2, 'continuity_candidate': 1}.get(item['status'], 0)
            if not best or rank > best[0]:
                best = (rank, item)
    if not best:
        return None
    rank, item = best
    return {'name': item['name'], 'status': 'confirmed' if rank == 3 else '확인 필요',
            'basis': '; '.join(item.get('reasons', [])) or '근거 기록 없음',
            'uncertain': item.get('uncertainties', [])}


# ------------------------------------------------------------------ 점수·길이
SENTENCE_WEIGHT = [('score', 10), ('repurchase', 10), ('conclusion', 10), ('wrapup', 9.5), ('compare', 9), ('intro', 9), ('describe', 9), ('taste', 8), ('con', 7), ('price', 7), ('pro', 7),
                   ('question', 6), ('cooking', 4)]
VISUAL_WEIGHT = {'eating': 7, 'crosssection': 6, 'cutting': 5, 'opening': 5, 'packaging': 5, 'cooking': 3}
MUST_KEEP = {'repurchase', 'conclusion', 'score'}
LABEL_KO = {'score': '점수', 'wrapup': '전체 총평', 'repurchase': '재구매 의사', 'conclusion': '결론', 'taste': '맛·식감 평가', 'con': '아쉬운 점', 'price': '가격',
            'pro': '장점', 'question': '질문', 'intro': '제품 소개', 'describe': '제품 설명', 'compare': '비교', 'cooking': '조리 설명', 'chat': '일반 발화'}


def sentence_score(unit):
    for label, weight in SENTENCE_WEIGHT:
        if label in unit['labels']:
            return weight
    return 2


def _subtract(interval, cuts):
    parts = [list(interval)]
    for c0, c1 in sorted(cuts):
        nxt = []
        for a, b in parts:
            if c1 <= a or c0 >= b:
                nxt.append([a, b])
            else:
                if a < c0:
                    nxt.append([a, c0])
                if c1 < b:
                    nxt.append([c1, b])
        parts = nxt
    return parts


def _overlap(a0, a1, b0, b1):
    return max(0., min(a1, b1) - max(a0, b0))


TAIL_MIN, TAIL_DEFAULT, TAIL_MAX = .2, .25, .35


def speech_tail(envelope, end, lo=None):
    """문장 끝 뒤로 얼마나 더 둘지(초). 말끝이 흐려지며 잦아드는 소리까지 살린다.

    envelope: {'rate': 초당 값 수, 'db': 10ms 음량(dB) 목록, 'floor': 바닥 소음, 'voice': 말소리 기준}.
    음량이 말소리 기준 아래로 60ms 이상 내려간 지점 + 60ms. 범위 0.2~0.35초(사용자 요청: 0.2~0.3초 더). 정보가 없으면 0.25초
    (인식기의 단어 끝 시간이 실제 말끝보다 이른 경우가 많아서, 1116 재현에서 0.2~0.3초를 더 둬야 자연스러웠다).
    """
    if not envelope:
        return TAIL_DEFAULT
    rate, db = envelope['rate'], envelope['db']
    threshold = envelope['floor'] + .2 * (envelope['voice'] - envelope['floor'])   # 잦아드는 말끝(작은 소리)까지 말소리로 본다
    start = int(end * rate)
    quiet = 0
    for i in range(start, min(len(db), start + int(TAIL_MAX * rate) + 1)):
        quiet = quiet + 1 if db[i] < threshold else 0
        if quiet >= 6:
            return min(TAIL_MAX, max(TAIL_MIN if lo is None else lo, (i - 5) / rate - end + .06))
    return TAIL_MAX if start < len(db) else TAIL_DEFAULT


RESTART_HEAD = 8


def find_restarts(bursts, gap=3.):
    """버벅이며 다시 말한 앞 시도(목소리 구간) 목록 [(시작, 끝)].

    bursts: 목소리(VAD) 구간마다 따로 받아 적은 글자 [{'start', 'end', 'text'}](시간 순).
    전체를 한 번에 받아 적으면 인식기가 반복을 한 번으로 줄여 적어서('먼저, 먼저 CU 소금우유는' → '먼저 CU 소금우유는')
    편집이 두 번 말한 소리를 그대로 남겼다(사용자: '이건 8점, 이건 8점 드릴게요 2번 반복한다니까?').
    바로 뒤 구간(3초 안)이 이 구간의 말로 다시 시작하면 이 구간은 앞 시도다. 마지막(끝까지 말한) 시도만 남긴다.
    1122 원본: '먼저' → '먼저 씨유 소금우유는', '밀크초콜릿에 소금을' → '밀크초콜릿에 소금우유 필링까지'.
    """
    from .conti import similar
    norm = lambda t: re.sub(r'[^가-힣A-Za-z0-9]', '', t or '')
    out = []
    for i, a in enumerate(bursts):
        x = norm(a.get('text'))
        if len(x) < 2:
            continue
        # 뒤 구간들을 이어 붙여 비교한다: 다시 말할 때 쉼에서 나뉘기도 한다('밀크초콜릿에서 소금을' →
        # '밀크초콜릿에' / '소금우유 필링이랑'). '네'·'음' 같은 한 글자 구간은 건너뛴다.
        y, end = '', a['end']
        b0 = bursts[i + 1]['start'] if i + 1 < len(bursts) else float('inf')
        for b in bursts[i + 1:]:
            if b['start'] - end > gap or len(y) >= min(len(x), RESTART_HEAD):
                break
            end = b['end']
            t = norm(b.get('text'))
            if len(t) >= 2:
                y += t
        k = min(len(x), RESTART_HEAD)
        if len(y) < k:
            continue
        # 앞 시도의 첫머리(최대 8글자)로 다시 시작하면 다시 말한 것('밀크초콜릿에 소금우유 필링까지' → '밀크초콜릿에서 소금을')
        # 세 글자 이하로 끊긴 시도는 첫 두 글자만 비슷해도(인식기가 '겉이'를 소리 나는 대로 '거치'로 적음) 바로 다시 말한 것
        short = len(x) <= 3 and b0 - a['end'] <= 1. and similar(x[:2], y[:2]) >= .6
        if short or similar(x[:k], y[:k]) >= .75:
            out.append((float(a['start']), float(a['end'])))
            continue
        # 끝에서 더듬은 시도: 앞 구간 끝 2~3글자가 뒤 구간 첫머리('저는 크런.. / 크런키한 식감이')
        if b0 - a['end'] > 1.:
            continue
        for t in (3, 2):
            if len(x) > t and x[-1] not in ENDINGS and x[-t] == y[0] and similar(x[-t:], y[:t]) >= .4:
                keep = len(x) - t
                if keep < 3:      # 앞에 남는 말이 짧으면('저는') 구간째 뺀다: 정상으로 다시 말한 뒤만 남긴다
                    out.append((float(a['start']), float(a['end'])))
                else:             # 글자 수 비율로 더듬은 끝부분만 뺀다
                    cut = a['start'] + (a['end'] - a['start']) * keep / len(x)
                    out.append((round(float(cut), 2), float(a['end'])))
                break
    return out


def broken_tails(bursts, gap=1.2):
    """말하다 멈추고 앞부분부터 다시 말한 곳 [(시작, 끝)]. bursts: [(시작, 끝, 단어들)], 단어는 따로 받아 적은 [시작, 끝, 글자].

    find_restarts는 첫머리가 같을 때만 잡는다. 귀멸의칼날 5종 자동 편집 소리를 다시 받아 적어 보니 세 곳이 남아 있었다:
    '김혈의 칸의 콜라오빵도 / 김여래 칼라 콜라보빵도 일반'(인식 글자가 달라 놓침), '저는 제니츠 컷 / 제니츠 크림 카스테라가',
    '근데 약간 심심한 / 약간 심심한 맛'(가운데부터 다시 말함). 앞 구간의 끝부분이 뒤 구간 첫머리와 비슷하면 그 끝부분을 뺀다.
    """
    from .conti import similar
    said = [(float(a), float(b), w, norm(''.join(t[2] for t in w))) for a, b, w in bursts]
    said = [t for t in said if len(t[3]) > 2 or norm(t[3])[-1:] in ENDINGS]   # '크흠' 같은 헛기침은 건너뛴다
    out = []
    for (a0, a1, x, whole), (b0, _, _, head) in zip(said, said[1:]):
        if b0 - a1 > 1.5:
            continue
        # 구간째 다시 말함('제가 편견을 갖고' / '제 편견을 갖고 햄버거는'): 인식기가 앞 글자를 빠뜨려도 두 글자까지 밀어 맞춘다
        k = len(whole)
        if k >= 5 and len(head) > k and any(similar(whole, head[o:o + k]) >= (.6 if k >= 7 and not o else .75) and critical_equal(whole, head[o:o + k])
                                             for o in range(3) if len(head) >= o + k):
            out.append((round(a0 - .35, 3), a1))   # 목소리 감지가 놓친 첫 글자('제가')까지
            continue
        if b0 - a1 > gap or whole[-1:] in ENDINGS:
            continue
        for i in range(1, len(x)):
            tail = norm(''.join(w[2] for w in x[i:]))
            k = len(tail)
            if k >= 4 and len(head) >= k and similar(tail, head[:k]) >= (.6 if k >= 7 else .7) and critical_equal(tail, head[:k]):
                out.append((round(max(a0, float(x[i][0])), 3), a1))
                break
    return out


def word_repeats(words, gap=.6):
    """한 숨에 같은 말을 두 번 한 곳의 앞쪽 [(시작, 끝)]. words: 목소리 구간을 따로 받아 적은 단어 [(시작, 끝, 글자)].

    사용자: '단어가 중복되면 안돼'(1122 '아니 맛은 맛은 있거든요?' 1145.6~1147.2초, 쉼 없이 이어 말함).
    같은 단어(또는 두 단어 묶음)가 바로 이어 나오면 앞의 것을 뺀다(뒤 단어 시작 직전까지).
    """
    norm = lambda t: re.sub(r'[^가-힣A-Za-z0-9]', '', t or '')
    out, i = [], 0
    while i < len(words):
        for n in (2, 1):
            a, b = words[i:i + n], words[i + n:i + 2 * n]
            if len(b) == n and all(norm(x[2]) for x in a) and [norm(x[2]) for x in a] == [norm(x[2]) for x in b] \
                    and b[0][0] - a[-1][1] < gap:
                out.append((float(a[0][0]), float(b[0][0])))
                i += n
                break
        else:
            i += 1
    return out


ENDINGS = set('요다데고서죠까네지게')   # 말이 끝난 글자: 다음 말이 우연히 같은 소리로 시작해도 더듬은 게 아니다


def split_bursts(envelope, speech, dip=.08, shortest=.3):
    """목소리(VAD) 구간을 그 안의 짧은 멈춤(0.08초 이상 조용)에서 더 나눈다.

    1122 원본 348.9~350.9초는 VAD 한 구간이지만 '이건 8점 드(0.15초 멈춤) 이건 8점 드릴게요'였다. 따로 받아 적어야
    앞 시도를 찾을 수 있다. 음량 정보가 없으면 그대로.
    """
    out = []
    for a, b in speech:
        a, b = float(a), float(b)
        if not envelope or b - a < 2 * shortest:
            out.append((a, b))
            continue
        rate, db = envelope['rate'], envelope['db']
        threshold = envelope['floor'] + .35 * (envelope['voice'] - envelope['floor'])
        cuts, run = [], 0
        for i in range(int(a * rate), min(len(db), int(b * rate))):
            run = run + 1 if db[i] < threshold else 0
            if run == int(dip * rate):
                cuts.append((i - run + 1) / rate)
            if run >= int(dip * rate):
                cuts[-1] = (cuts[-1], (i + 1) / rate) if not isinstance(cuts[-1], tuple) else (cuts[-1][0], (i + 1) / rate)
        t = a
        for c in cuts:
            x, y = c if isinstance(c, tuple) else (c, c)
            if x - t >= shortest and b - y >= shortest:
                out.append((t, x))
                t = y
        out.append((t, b))
    return out


def retold(start, end, voice, restarts, taken=(), reach=3.):
    """목소리가 모두 '다시 말한 앞 시도'인 문장 → 뒤에 다시 말한 목소리 구간 (시작, 끝), 없으면 None.

    1122 원본 349~351초 '이건 8점 드(멈춤) 이건 8점 드릴게요'만 받아 적혔고, 끝까지 다시 말한 351.7~352.9초
    '이거는 8점 드릴게요'에는 단어가 없었다. 앞 시도 바로 뒤(3초 안) 단어 없는 목소리를 그 문장으로 쓴다.
    taken: 다른 문장 단어가 있는 시간 [(시작, 끝)].
    """
    mine = [(a, b) for a, b in restarts if a < end + .5 and b > start - .5]
    if not mine or any(a < end and b > start for a, b in voice):
        return None
    t = max(b for _, b in mine)
    out = []
    for a, b in voice:
        if a < t or a - (out[-1][1] if out else t) > (reach if not out else .7):
            if out:
                break
            continue
        if any(x < b and y > a for x, y in taken):
            break
        out.append((a, b))
    if not out:
        # 인식기 단어 시간이 늦게 찍혀(최대 1.5초) 실제 목소리가 앞 시도보다 앞에 있는 경우
        # (1122 395.1초 'GS 호지차부터는' → 단어는 397.1초, 397.8초는 '겉이 닼' 끊긴 시도)
        first = min(a for a, _ in mine)
        before = [(a, b) for a, b in voice if first - 1.5 <= b <= first and not any(x < b and y > a for x, y in taken)]
        if before:
            return before[-1]
    return (out[0][0], out[-1][1]) if out else None


def lead_before_restart(start, s0, gaps, voice, restarts, lo):
    """문장 첫머리가 끊긴 시도(뺀 구간)였으면, 인식기 시간이 늦어 그보다 앞에 있는 실제 첫마디를 붙인다 → (s0, gaps).

    1122 원본: 395.1초 'GS 호지차부터는' / 397.8초 '겉이 닼'(뺌) / 398.7초 '겉이 다크 초콜릿인데'. 단어는 397.1초부터
    찍혀서 첫마디 'GS 호지차부터는'이 빠졌다.
    """
    cut = [a for a, b in restarts if b <= s0 + .05 and b > start - VOICE_REACH]
    if not cut:
        return s0, gaps
    lead = [(a, b) for a, b in voice if min(cut) - 1.5 <= b <= min(cut) and a >= lo]
    if not lead:
        return s0, gaps
    return lead[-1][0], [(lead[-1][1], s0)] + list(gaps)


def voiced(analysis):
    """목소리(VAD) 구간에서 버벅이며 다시 말한 앞 시도(analysis['restarts'])를 잘라 낸 것."""
    restarts = sorted((float(x), float(y)) for x, y in analysis.get('restarts') or [])
    out = []
    for a, b in analysis.get('speech') or []:
        pieces = [(float(a), float(b))] if b > a else []
        for x, y in restarts:
            if any(q0 < y and q1 > x for q0, q1 in pieces):
                pieces = [p for q0, q1 in pieces for p in ((q0, min(q1, x)), (max(q0, y), q1)) if p[1] - p[0] >= .05]
        edges = [t for x, y in restarts for t in (x, y)]
        touch = lambda t: any(abs(t - e) < .02 for e in edges)
        # 앞 시도 두 개 사이에 낀 짧은 멈춤 조각(0.25초 미만)은 남기지 않는다('이건 8점 드 | 이건 8점 드릴게요' 사이)
        out += [(a0, b0) for a0, b0 in pieces if b0 - a0 >= .25 or not (touch(a0) and touch(b0))]
    return out


HEAD_MAX = .6   # 조용한 곳을 못 만났을 때(씹는 소리 등) 목소리(VAD) 시작보다 앞으로 당길 수 있는 최대 거리
# 말 첫머리 안의 짧은 조용함(받침·된소리 앞 막힘, 약 0.1초)은 말이 이어지는 것으로 본다.
# 퐁신당 1206 '(숫자) 칸을 열면': '칸' 뒤 60~80ms 막힘에서 멈춰 '칸'의 첫소리가 잘렸다(사용자: '말이 끊긴 부분').
HEAD_CLOSURE = 12
HEAD_FAR = 2.   # HEAD_MAX까지 당겨도 아직 말하는 중이면 여기까지 더 찾아본다(조용한 곳을 만날 때만)


def _loud(envelope, a, b, share=.6):
    """a~b초가 대부분 조용하지 않은지."""
    level = envelope['floor'] + .5 * (envelope['voice'] - envelope['floor'])
    part = envelope['db'][int(a * envelope['rate']):int(b * envelope['rate'])]
    return len(part) > 0 and sum(v >= level for v in part) >= share * len(part)


def speech_head(envelope, start, lo=0.):
    """목소리(VAD) 시작이 실제 말 시작보다 늦을 때 실제 시작(초).

    1122 원본: '단짠단짠한데'(VAD 324.66초)와 '호지차 맛이 난다'(VAD 461.59초)는 실제 말소리가 0.35~0.4초 먼저
    시작했다. VAD 시작부터 잘라 '짠한데', 'ㅈ차맛'처럼 첫 글자가 잘렸다(사용자 피드백 '중간중간 끊겨'). 음량이 말소리 크기
    (바닥과 말소리 기준의 가운데)로 이어지는 곳까지 최대 HEAD_FAR초 앞으로 당긴다(받침 앞 짧은 막힘은 건너뜀). 정보가 없으면 그대로.
    """
    if not envelope:
        return start
    rate, db = envelope['rate'], envelope['db']
    threshold = envelope['floor'] + .5 * (envelope['voice'] - envelope['floor'])
    i = min(len(db), int(start * rate))
    first, quiet = i, 0
    near, first_near = int((start - HEAD_MAX) * rate), i
    for j in range(i - 1, max(-1, int(max(lo, start - HEAD_FAR) * rate) - 1), -1):
        if db[j] >= threshold:
            first, quiet = j, 0
            first_near = j if j >= near else first_near
        else:
            quiet += 1
            if quiet > HEAD_CLOSURE:   # 귀멸의칼날 5종 808.8초 '살짝 뻑뻑한 감은 있는데': VAD는 810.46초부터라 '퍽 감은'으로 시작했다
                break
    else:
        first = first_near   # 조용한 곳을 못 만났다: 말 시작이 아니라 계속되는 소리(씹는 소리 등)
    return max(lo, min(start, first / rate - .05)) if first < i else start


VOICE_LEAD = .15        # 실제 목소리(VAD) 시작 앞 여유: 첫 자음이 잘리지 않게
VOICE_REACH = 1.2       # 인식기 단어 시간이 실제 목소리보다 늦을 때 앞으로 당겨 올 수 있는 최대 거리
# 완성본 61개(2026-07~12) 실측: 가장 긴 무음 중앙값 0.13초, 말이 깔린 비율 98%. 사용자 최종본 1215는 0.15초 넘는 무음 0개.
PAUSE_KEEP = (.1, .06)   # 문장 안 쉼을 줄일 때 남기는 앞·뒤 여유(합 0.16초 = 짧은 숨)
PAUSE_LONG = .3          # 이보다 긴 문장 안 쉼은 줄인다


def snap_to_voice(start, end, voice, lo=0., hi=float('inf'), swallow=False):
    """인식기(Whisper) 문장 시간 → 실제 목소리(VAD) 기준 시간.

    실제 원테이크 먹방 원본(1122 가나 프리미엄)에서 Whisper 단어 시간이 실제 목소리보다 0.4~1초 늦거나
    말끝이 0.4초 이상 무음 쪽으로 늘어나 있었다. 그대로 자르면 문장 첫 단어가 잘리고 끝에 무음이 남는다.
    voice: [[시작, 끝], ...] 원본 전체 VAD 말소리 구간. lo/hi: 앞 문장 끝·뒤 문장 시작(넘지 않음).
    반환: (목소리 시작, 목소리 끝, 문장 안 무음 [(a, b), ...]).
    """
    if not voice:
        return start, end, []
    inside = [(a, b) for a, b in voice if b > start and a < end]
    if not inside:
        return start, end, []
    before = [(a, b) for a, b in voice if b <= inside[0][0]]
    if before and before[-1][1] > start - .35 and before[-1][0] >= lo and before[-1][0] >= start - VOICE_REACH:
        inside.insert(0, before[-1])   # 인식기가 첫 단어를 늦게 찍었다: 바로 앞 목소리가 이 문장의 시작
    s = max(inside[0][0], start - VOICE_REACH, lo)
    e = min(inside[-1][1], hi, end + .6)
    covered = sum(max(0., min(b, end) - max(a, start)) for a, b in inside)
    if covered < .4 * (end - start) and not swallow:   # 반복을 삼킨 긴 단어가 있으면 덮인 비율이 원래 낮다
        # 배경 소음이 커서 VAD가 목소리를 일부만 잡은 경우: 인식기 시간에서 0.25초까지만 줄인다(말 잘림 방지).
        s, e = min(s, start + .25), max(e, min(end - .25, hi))
    if e - s < .15:
        return start, end, []
    gaps = [(b, a) for (_, b), (a, _) in zip(inside, inside[1:]) if s < b < a < e]
    return s, e, gaps


SWALLOW = 1.5   # 단어 하나가 이보다 길면 인식기가 그 사이 말(같은 말 반복·재시작)을 받아 적지 않고 삼킨 것


def skip_swallowed(s0, s1, gaps, word_times, tol=.3):
    """인식기가 받아 적지 않은 '같은 말 반복'을 뺀다 → (새 시작, 새 쉼 목록).

    실제 원본(1122 가나 프리미엄 134~144초): '필링까지'가 133.2~141.6초 한 단어로 찍혔고, 그 사이 목소리 구간 3개는
    같은 말을 다시 시작한 부분이었다(사용자: '두 번씩 말하는 버그'). 완성본 1123은 마지막 시도(138초~)만 썼다.
    그래서 긴 단어가 덮는 목소리 구간 중 다른 단어가 시작하지 않는 구간은 마지막 하나만 남긴다.
    """
    pieces, t = [], s0
    for a, b in sorted(gaps):
        pieces.append((t, a))
        t = b
    pieces.append((t, s1))
    starts = [w0 for w0, _ in word_times]
    def spoken(p):
        return any(p[0] - tol <= x <= p[1] + tol for x in starts)
    drop = set()
    for w0, w1 in word_times:
        if w1 - w0 <= SWALLOW:
            continue
        silent = [i for i, p in enumerate(pieces) if p[1] > w0 - tol and p[0] < w1 and not spoken(p)]
        drop |= set(silent[:-1])
    if not drop or len(drop) >= len(pieces):
        return s0, gaps
    kept = [p for i, p in enumerate(pieces) if i not in drop]
    return kept[0][0], [(a[1], b[0]) for a, b in zip(kept, kept[1:])]


def _units_for_asset(asset, frames, evidence, rules, notes):
    """한 원본의 편집 단위(문장 단위 + 음성 없는 보존 장면 단위)."""
    duration = asset['metadata']['duration']
    words = [w for w in asset['analysis'].get('words', []) if 0 <= w['start'] < w['end'] <= duration + .001]
    sentences = mark_redundant(split_sentences(words, duration, join=bool(rules.get('bite_bed')),
                                               bursts=asset['analysis'].get('burst_words')))
    shots = build_shots(frames)
    fast = rules['fast']
    pre = .08 if fast else .12
    envelope = asset.get('_envelope')
    voice = voiced(asset['analysis'])
    restarts = [(float(x), float(y)) for x, y in asset['analysis'].get('restarts') or []]
    prev_end = 0.
    for i, s in enumerate(sentences):
        nxt = sentences[i + 1]['start'] if i + 1 < len(sentences) else duration
        prev_end = max([prev_end] + [b - .05 for a, b in s.get('skips', []) if b <= s['start'] + .15])
        if restarts and not any(a < s['end'] and b > s['start'] for a, b in voice) \
                and any(a < s['end'] and b > s['start'] for a, b in restarts):
            # 같은 말을 반복했다고 이미 뺀 문장(mark_redundant)의 목소리는 이 문장이 다시 쓸 수 있다('이마트24도 허니페어인데' 세 번)
            again = retold(s['start'], s['end'], voice, restarts, [(x['start'], x['end']) for x in sentences if x is not s and not x['drop']])
            if again:   # 끝까지 다시 말한 목소리(단어 없음)를 이 문장으로 쓴다('이건 8점 드…' → '이거는 8점 드릴게요')
                s.update(start=again[0], end=again[1], word_times=[])
                nxt = sentences[i + 1]['start'] if i + 1 < len(sentences) else duration
            else:       # 1122 '밀크초콜릿에 소금을': 뒤 문장에서 다시 말했다
                s['drop'] = s.get('drop') or ('retake', '버벅이며 다시 말한 앞 시도(뒤에 다시 말함)')
        swallow = any(w1 - w0 > SWALLOW for w0, w1 in s.get('word_times', []))
        s0, s1, gaps = snap_to_voice(s['start'], s['end'], voice, prev_end, nxt, swallow)
        if gaps:
            s0, gaps = skip_swallowed(s0, s1, gaps, s.get('word_times', []))
        s0, gaps = lead_before_restart(s['start'], s0, gaps, voice, restarts, prev_end)
        if envelope:
            # VAD가 늦게 잡은 말 시작(문장 첫머리, 문장 안 쉼 뒤)을 실제 음량으로 당긴다
            s0 = speech_head(envelope, s0, prev_end)
            gaps = [(a, max(a, speech_head(envelope, b, a))) for a, b in gaps]
            gaps = [(a, b) for a, b in gaps if b - a > .05]
            if rules.get('bite_bed') and NAME_END.search(s['text']):
                # '카이가쿠 스테이크버거'의 '쿠 스'처럼 숨으로 내는 소리는 목소리 감지가 놓친다: 이름 안의 소리 나는 틈은 자르지 않는다
                gaps = [(a, b) for a, b in gaps if b - a > 1.5 or not _loud(envelope, a, b)]
        s['voice'] = (s0, s1, gaps) if (s0, s1) != (s['start'], s['end']) or gaps else None
        prev_end = s1 if s['voice'] else s['end']
    units = []
    for s in sentences:
        if s.get('voice'):
            # 실제 목소리 시간으로 교체. 문장 안 긴 쉼(무음)도 목소리 기준으로 다시 잡는다.
            s0, s1, gaps = s['voice']
            s = {**s, 'start': s0, 'end': s1, 'pauses': gaps, 'voice_pre': VOICE_LEAD}
        roles = [(sh['role'], _overlap(s['start'], s['end'], sh['start'], sh['end'])) for sh in shots]
        roles = [r for r, o in sorted(roles, key=lambda x: -x[1]) if o > 0]
        rows = [r for r in frames if r['start'] < s['end'] and r['end'] > s['start']]
        labels = [l for l in s['labels'] if l in LABEL_KO] or ['chat']
        lead = s.get('voice_pre', pre)
        # 무음 삭제(사용자 2026-11-23 '초반 후킹 10초 빼곤 무음 삭제해줘'): 문장 앞뒤 여유를 말소리가 끝나는 곳까지만
        quiet = rules.get('no_silence') and envelope
        if quiet:
            lead = min(lead, .08)
        tail = speech_tail(envelope, s['end'], .06) if quiet else speech_tail(envelope, s['end'])
        if quiet and 'sentence_gap' in rules:
            # 문장 사이 쉼을 정한 값(0.01초)으로: 말 시작은 소리 시작에 딱, 말끝은 소리가 잦아드는 곳 + 그 값
            lead = 0.
            tail = max(rules['sentence_gap'], speech_tail(envelope, s['end'], 0.) - .06 + rules['sentence_gap'])
        unit = {'kind': 'speech', 'asset_id': asset['id'], 'filename': asset['name'],
                'start': max(0., s['start'] - lead), 'end': min(duration, s['end'] + tail), 'speech_start': s['start'],
                'speech_end': s['end'], 'text': s['text'], 'labels': labels, 'role': labels[0],
                'visual_roles': roles[:2], 'confidence': s['confidence'], 'drop': s['drop'],
                'review': list(s['review']), 'negated': s['negated'], 'numbers': s['numbers'],
                'texture': s['texture'], 'mistake': s['mistake'], 'complete': s['complete']}
        if rules.get('tight') or quiet:
            # 문장 안의 쉼도 뺀다. 쉼 앞 단어의 말끝은 살린다(말끝 흐림 방지).
            cuts = []
            for a, b in s.get('pauses', []):
                if rules.get('event'):
                    c0, c1 = a + (speech_tail(envelope, a, .06) if envelope else .06), b - EVENT_PAUSE_KEEP
                else:
                    c0, c1 = (a + speech_tail(envelope, a, .06), b - .08) if quiet else (a + speech_tail(envelope, a), b - pre)
                if c1 - c0 >= (EVENT_PAUSE_MIN if rules.get('event') else .12):
                    cuts.append((c0, c1))
            unit['pauses'] = cuts
        elif s.get('voice'):
            # 먹방 등: 문장 안에서 0.5초 넘게 멈춘 곳(씹는 중·생각 중)은 0.3초 숨만 남기고 줄인다.
            unit['pauses'] = [(a + PAUSE_KEEP[0], b - PAUSE_KEEP[1]) for a, b in s['pauses']
                              if b - a > PAUSE_LONG and b - PAUSE_KEEP[1] - (a + PAUSE_KEEP[0]) >= .15]
        inside = [(max(x, unit['start']), min(y, unit['end'])) for x, y in restarts + [(a - .03, b - .05) for a, b in s.get('skips', []) if a > unit['start'] + .1] if x < unit['end'] - .05 and y > unit['start'] + .05]
        if inside:
            # 다시 말한 앞 시도·두 번 말한 단어는 말끝 여유 없이 정확히 잘라 낸다(쉼 자르기와 합친다)
            cuts = sorted(list(unit.get('pauses', [])) + inside)
            merged = []
            for a, b in cuts:
                if merged and a <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(merged[-1][1], b))
                else:
                    merged.append((a, b))
            unit['pauses'] = merged
        if s['confidence'] < .5:
            unit['review'].append('인식 신뢰도 낮음 · 원음 확인 필요')
        prod = product_for(rows, evidence, asset['id'])
        if prod:
            unit['product'] = prod
        units.append(unit)
    # 인식기가 쉼 때문에 한 설명을 여러 조각으로 나눈 경우("먼저 CU 소금우유는" / "밀크초콜릿에" / "필링까지 캐러멜칩이 들어갔다는데"):
    # 제품 설명·비교 문장과 4초 안으로 붙은 이름 없는 조각도 같은 설명으로 본다(말이 중간에 끊기지 않게).
    for _ in range(3):
        for a, b in zip(units, units[1:]):
            if b['speech_start'] - a['speech_end'] > 4:
                continue
            for x, y in ((a, b), (b, a)):
                if x['labels'] == ['chat'] and set(y['labels']) & {'describe', 'compare', 'intro'}:
                    x['labels'], x['role'] = ['describe'], 'describe'
    spans = [(u['speech_start'], u['speech_end']) for u in units]
    for sh in ([] if rules.get('tight') and not rules.get('event') else shots):   # 말 위주 편집(해석 영상)은 말 없는 장면을 따로 넣지 않는다
        if sh['role'] not in rules['keep']:
            continue
        # 음성과 겹치는 부분을 빼고 남는 '말 없는' 장면 조각만 별도 단위로
        pieces = [[sh['start'], min(sh['end'], duration)]]
        for a, b in spans:
            nxt = []
            for p0, p1 in pieces:
                if b <= p0 or a >= p1:
                    nxt.append([p0, p1])
                else:
                    if a - p0 >= .25:
                        nxt.append([p0, a])
                    if p1 - b >= .25:
                        nxt.append([b, p1])
            pieces = nxt
        rows = [r for r in frames if r['id'] in set(sh['frames'])]
        prod = product_for(rows, evidence, asset['id'])
        for p0, p1 in pieces:
            if p1 - p0 < .3:
                continue
            cap = rules.get('max_silent', STYLES[rules['style']]['max_silent_visual'])
            trimmed = p1 - p0 > cap
            unit = {'kind': 'visual', 'asset_id': asset['id'], 'filename': asset['name'], 'start': p0,
                    'end': p0 + cap if trimmed else p1, 'role': sh['role'], 'labels': [sh['role']], 'visual_roles': [sh['role']],
                    'text': '', 'review': [], 'drop': None,
                    'trimmed_tail': (p0 + cap, p1) if trimmed else None}
            if sh['role'] == 'eating':
                unit['review'].append('먹는 장면은 시각 모델 판단 · 원본 확인 권장')
            if prod:
                unit['product'] = prod
            units.append(unit)
    if rules.get('bite_bed'):
        _name_on_camera(units, frames, voice, envelope)
    bed = _bed_footage(units, frames, asset, duration) if rules.get('bite_bed') else None
    if bed is not None:
        units = [u for u in units if u['kind'] != 'visual'] + bed
    elif rules.get('hold_crosssection'):
        units = _hold_crosssections(units, frames, rules['hold_crosssection'])
    if rules.get('whole_bite') or (rules.get('bite_bed') and bed is None):
        units = _whole_bites(units, frames, voice, asset, duration)
    if bed is not None:
        pass
    elif rules.get('bite_bed'):   # 단독으로 넣지 않고 맛 평가 소리 아래에 깔 화면 재료로만 쓴다(_bite_bed)
        for u in units:
            if u.pop('whole_bite', None):
                u.pop('bite', None)
                u['bed'] = 'bites'
            elif u.get('hold'):
                u['bed'] = 'hold'
    elif rules.get('bites') and not rules.get('talk_on_own_shot'):
        units = _add_bites(units, sentences, frames, voice, asset, duration)
    return sorted(units, key=lambda u: (u['start'], u['end']))


HOLD_SECONDS = 2.   # 두 쪽 겹친 단면을 보여 주는 길이(완성본 기준). 귀멸의칼날 v4.8에서 사용자가 받아들인 길이
HOLD_GAP = 20.      # 단면 장면끼리 이만큼 가까우면 같은 제품의 단면으로 보고 하나만 쓴다


def _hold_crosssections(units, frames, hold):
    """제품마다 두 쪽 겹친 단면: 들고 있는 원래 장면(살짝 움직임) 중 단면이 가장 잘 보이는 순간을 가운데로 hold초.

    귀멸의칼날 5종 피드백: '빵 겹친 모습을 움직이지 말고 더 길게, 각 빵마다' → 멈춘 화면을 넣었더니 '완전 정지 화면 넣으면
    어떡해, 후킹처럼 살짝 움직이는 장면을 넣어야지'. 그래서 원본 구간을 그대로 쓰고 길이만 늘린다.
    """
    out, last = [], -1e9
    for u in sorted(units, key=lambda u: u['start']):
        if u['kind'] == 'visual' and u['role'] == 'crosssection':
            p0, p1 = u['start'], (u['trimmed_tail'][1] if u.get('trimmed_tail') else u['end'])
            if p0 - last < HOLD_GAP:
                continue
            t = _best_moment(frames, p0, p1, ('crosssection', 'cream', 'holding'))
            t = (p0 + p1) / 2 if t is None else t
            a = min(max(p0, t - hold / 2), max(p0, p1 - hold))
            u = {**u, 'start': a, 'end': min(p1, a + hold), 'trimmed_tail': None, 'hold': True}
            last = a
        out.append(u)
    return out


NAME_RETAKE = 25.   # 제품 이름을 다시 말한 테이크로 보는 거리(초)


def _name_on_camera(units, frames, voice, envelope):
    """제품 이름을 여러 번 말했으면 포장이 가장 잘 보이는 테이크를 쓴다.

    귀멸의칼날 5종: '카이가쿠 스테이크버거'를 방을 걸어가며 한 번(1263초), 봉지를 들고 한 번(1280초) 말했다. 인식기는 뒤의 것을
    '스테이크버거.'로만 적어 끊긴 시도로 빠졌고, 완성본에 빈 방이 나왔다. 최종본은 봉지를 든 뒤의 것이다.
    """
    def shown(u):
        rows = [r['similarities'].get('packaging', 0) for r in frames
                if r.get('similarities') and r['start'] < u['speech_end'] and r['end'] > u['speech_start']]
        return sum(rows) / len(rows) if rows else None
    named = [u for u in units if u['kind'] == 'speech' and NAME_END.search(u['text']) and _said(u) <= 5]
    for i, a in enumerate(named):
        for b in named[i + 1:]:
            x, y = norm(a['text']), norm(b['text'])
            if b['speech_start'] - a['speech_end'] > NAME_RETAKE or a['drop'] and b['drop'] or not (x.endswith(y) or y.endswith(x)):
                continue
            pa, pb = shown(a), shown(b)
            if pa is None or pb is None or abs(pa - pb) < .02:
                continue
            good, bad = (b, a) if pb > pa else (a, b)
            if len(norm(good['text'])) < len(norm(bad['text'])):   # 인식기가 빠뜨린 앞말('카이가쿠')의 소리까지
                good['text'], good['labels'], good['role'] = bad['text'], bad['labels'], bad['role']
                reach = [v0 for v0, v1 in voice if good['start'] - 1.2 <= v0 < good['start'] and v1 >= good['start'] - .8]
                good['start'] = good['speech_start'] = speech_head(envelope, min(reach + [good['start']]))
            good['drop'], bad['drop'] = None, ('retake', '포장을 들고 말한 테이크를 씀')


BED_TAGS = 4        # '먹기' 태그가 이만큼 모여 있어야 먹는 구간으로 본다(포장을 뜯는 장면에도 한두 장은 붙는다)
BED_TAG_GAP = 15.   # 태그 사이가 이보다 벌어지면 다른 구간
BED_HOLD_REACH = 90.   # 겹친 단면은 첫 입 앞 이만큼 안에서 찾는다


def _bed_footage(units, frames, asset, duration):
    """맛 평가 아래에 깔 화면: 제품마다 '먹기' 태그가 가장 많이 모인 구간 하나 + 그 직전의 겹친 단면. 태그가 모인 곳이 없으면 None.

    귀멸의칼날 5종을 장면 인식까지 돌려 보니 '말없는 8초 이상 = 먹는 중'이 틀렸다. 말없이 포장을 뜯고 전자레인지를 돌리는
    시간이 더 길어서, 후킹과 첫 제품 아래에 봉지 뜯는 화면이 깔리고 제품 이름은 '먹기 시작한 뒤의 말'로 잘렸다.
    '먹기' 태그는 실제 먹방에서 23%, 그 밖에서 1%라서 모인 곳만 보면 다섯 제품 모두 실제 먹방과 맞았다.
    """
    groups = []
    for r in sorted((r for r in frames if 'eating' in (r.get('tags') or {})), key=lambda r: r['start']):
        if groups and r['start'] - groups[-1][-1]['end'] <= BED_TAG_GAP:
            groups[-1].append(r)
        else:
            groups.append([r])
    groups = [g for g in groups if len(g) >= BED_TAGS]
    if not groups:
        return None
    scores = sorted(u['speech_end'] for u in units if u['kind'] == 'speech' and 'score' in u['labels'])
    picked = {}   # 점수를 말하면 다음 제품. 같은 제품 안에서는 태그가 가장 많은 구간(같으면 평가에 가까운 뒤쪽)
    for g in groups:
        k = sum(t <= g[0]['start'] for t in scores)
        if not scores:
            k = g[0]['start']
        if k not in picked or len(g) >= len(picked[k]):
            picked[k] = g
    # 소리는 안 쓰는 화면이라 씹는 소리(목소리로 잡힌 것)는 상관없다. 입으로 말하는 화면만 뺀다
    spoken = [(u['speech_start'], u['speech_end']) for u in units if u['kind'] == 'speech' and u['speech_end'] - u['speech_start'] < 8]
    out = []

    def add(a, b, role, kind):
        out.append({'kind': 'visual', 'asset_id': asset['id'], 'filename': asset.get('name', ''), 'start': a, 'end': b, 'role': role,
                    'labels': [role], 'visual_roles': [role], 'text': '', 'drop': None, 'review': [], 'bed': kind})
    for g in picked.values():
        s0, s1 = max(0., g[0]['start'] - BITE_EDGE[0]), min(duration, g[-1]['end'] + BITE_EDGE[1])
        since = max([t for t in scores if t <= s0] + [0., s0 - BED_HOLD_REACH])
        cross = [r for r in frames if 'crosssection' in (r.get('tags') or {}) and since <= r['start'] < s0]
        t = _best_moment(cross, since, s0, ('crosssection', 'cream', 'holding'))
        if t is None and cross:
            t = cross[len(cross) // 2]['start']
        if t is None:
            t = _best_moment(frames, max(since, s0 - 30), s0 - 1, ('crosssection', 'cream', 'holding'))
        if t is not None:
            a = max(since, t - .2)
            add(a, min(s0, a + BED_HOLD * 1.3), 'crosssection', 'hold')
        for a, b in _subtract([s0, s1], spoken):
            if b - a >= 1.5:
                add(a, b, 'eating', 'bites')
    return out


BITE_EDGE = (.5, 1.5)   # 첫 '먹기' 장면 앞·마지막 '먹기' 장면 뒤 여유(베어 무는 동작·마지막 씹기)


def _whole_bites(units, frames, voice, asset, duration):
    """말없이 먹는 구간(8초 이상)을 첫 입부터 마지막 입까지 통째로 넣는다. 씹는 소리 그대로.

    귀멸의칼날 5종: 말소리만 남겼더니 '먹방 장면이 아예 사라졌는데', 2입만 넣었더니 '더 길게', 그다음
    '반쪽 다 먹는 장면 걍 다 넣어줘'. 이 구간은 길이 때문에 빼지 않는다(목표 길이 계산에서도 뺀다).
    """
    spoken = sorted([(u['speech_start'], u['speech_end']) for u in units if u['kind'] == 'speech' and not u['drop']]
                    + [tuple(v) for v in voice])
    edges, t = [], 0.
    for a, b in spoken:
        if a > t:
            edges.append((t, a))
        t = max(t, b)
    edges.append((t, duration))
    eats = sorted((r for r in frames if 'eating' in (r.get('tags') or {})), key=lambda r: r['start'])
    sessions = []
    for a, b in edges:
        if b - a < EAT_SESSION:
            continue
        inside = [r for r in eats if a <= r['start'] < b]
        if inside:
            s0, s1 = max(a + .1, inside[0]['start'] - BITE_EDGE[0]), min(b - .05, inside[-1]['end'] + BITE_EDGE[1])
        elif _best_moment(frames, a + .5, b - .5, ('eating',)) is not None:
            s0, s1 = a + .3, b - .3   # '먹기' 태그는 드물다: 말없는 구간 전체를 쓰고 확인을 부탁한다
        else:
            continue
        for h in units:   # 단면을 들어 보인 뒤 먹기 시작한다: 단면 장면과 겹치지 않게
            if h.get('hold') and a - .01 <= h['start'] < s1 and h['end'] > s0:
                s0 = h['end']
        if s1 - s0 >= 3.:
            sessions.append((s0, s1, bool(inside)))
    if not sessions:
        return units
    keep = [u for u in units if u['kind'] != 'visual' or u.get('hold')
            or not any(u['start'] < y and u['end'] > x for x, y, _ in sessions)]
    for s0, s1, tagged in sessions:
        keep.append({'kind': 'visual', 'asset_id': asset['id'], 'filename': asset.get('name', ''), 'start': s0, 'end': s1,
                     'role': 'eating', 'labels': ['eating'], 'visual_roles': ['eating'], 'text': '', 'drop': None,
                     'review': [] if tagged else ['먹방 시작·끝은 시각 모델 판단 · 원본 확인 권장'],
                     'bite': True, 'whole_bite': True})
    return keep


# 귀멸의칼날 5종 최종본 실측(완성본 시간): 맛 평가 아래 화면 35컷, 컷당 중앙값 0.67초·평균 0.86초, 첫 컷은 겹친 단면 0.4~0.7초
BED_HOLD = .6
SPLINTER = .3   # 쉼을 자르고 남은 이보다 짧은 조각은 말이 아니라 숨·입소리다
BED_SHOT = .9
BED_FACE = {'score', 'conclusion', 'repurchase', 'wrapup'}   # 이 말은 카메라를 보고 하는 원래 장면 그대로


NAME_END = re.compile(r'(빵|버거|샌드(위치)?|카스[테타]라|케이?크|롤|쿠키|도넛|타르트|파이|크로와상|베이글|김밥|라면|컵밥|도시락|핫도그|떡|젤리|우유|아이스크림|초콜릿)\s*[.,!]?\s*$')

CTA = re.compile(r'댓글.{0,8}(달아|남겨|알려|적어)|(구독|팔로우).{0,12}(부탁|해\s*주|눌러)')


TASTED = re.compile(TASTE + r'|맛도|어울|나쁘지|뻑뻑|잘\s*뽑')


def _after_bite(kept):
    """제품별로 먹기 시작한 뒤의 소감은 올리고, 먹기 전 잡담(포장 뜯기·감탄)은 내린다. {id(단위): 가산점}"""
    out, asset, block, eaten = {}, None, 0, False
    has = {u['asset_id'] for u in kept if u.get('bed') == 'bites'}
    for u in sorted((u for u in kept if u['asset_id'] in has), key=lambda u: (u['asset_id'], u['start'])):
        if u['asset_id'] != asset:
            asset, block, eaten = u['asset_id'], block + 1, False
        if u.get('bed') == 'bites':
            eaten = True
        elif u['kind'] == 'speech' and 'score' in u['labels']:
            block, eaten = block + 1, False
        elif u['kind'] == 'speech':
            u['taste_of'] = block
            tasted = set(u['labels']) & {'taste', 'pro', 'con'}
            if 'wrapup' in u['labels'] or 'conclusion' in u['labels']:
                continue
            if eaten and len(u['text'].split()) >= 3 and (tasted or TASTED.search(u['text'])):
                out[id(u)] = 3.
            elif not tasted:   # '누구더라?', '편의점 발전 많이 했구나'
                out[id(u)] = -3.
    return out


def _said(u):
    """쉼을 뺀 말 길이(초)."""
    return u['end'] - u['start'] - sum(b - a for a, b in u.get('pauses') or [] if u['start'] < a < b < u['end'])


def _anchor_hook(kept):
    """첫 제품 이름이 나오기 전 도입부: 첫 질문 한 문장과 그 뒤 마지막 완성 문장만 남긴다. (남은 단위, 뺀 단위)

    귀멸의칼날 5종 최종본의 첫 3.9초 = '콜라보빵도 일반 빵처럼 맛있을까요?' + '오직 맛으로만 다섯 종류를 비교해보겠습니다'.
    실제로 돌려 보니 자동 편집은 질문을 '우선순위 낮은 맛 평가'로 빼고 덜 중요한 부연으로 시작했다.
    """
    talk = sorted((u for u in kept if u['kind'] == 'speech'), key=lambda u: u['start'])
    if len({u['asset_id'] for u in talk}) != 1:
        return kept, []   # 원본이 여러 개면 어느 영상이 도입부인지 알 수 없다
    name = next((i for i, u in enumerate(talk) if u.get('named') and not CTA.search(u['text'])), None)
    zone = talk[:name] if name else []
    ask = next((u for u in zone if len(u['text'].split()) >= 3 and re.search(r'까요|[?]', u['text'])), None)
    if not ask:
        return kept, []
    after = [u for u in zone if u['start'] > ask['start'] and len(u['text'].split()) >= 3 and u.get('complete')]
    keep = [ask] + after[-1:]
    for u in keep:
        u['intro_anchor'] = True
    out = [u for u in zone if not any(u is k for k in keep) and u.get('conti') is None]   # 콘티에 적은 대사는 남긴다
    return [u for u in kept if not any(u is x for x in out)], out


def _anchor_names(kept):
    """제품마다 이름을 말한 장면 하나는 길이를 줄여도 남기고, 봉지를 든 얼굴 화면 그대로 둔다.

    '탄지로 초코 회오리빵'처럼 이름만 말한 짧은 말은 평가도 설명도 아니라 '일반 발화'로 분류된다. 귀멸의칼날 5종 받아쓰기로
    돌려 보니 이름이 가장 먼저 잘려 나갔다. 먹기 전에 여러 번 말했으면 마지막 것(고쳐 말한 것)을 쓴다. '빵,' 같은 한 단어는 이름이 아니다.
    끝의 '댓글로 달아주세요 · 구독, 팔로우 부탁드립니다'도 같이 남긴다.
    """
    for asset_id in {u['asset_id'] for u in kept}:
        found, eaten = None, False
        for u in sorted((u for u in kept if u['asset_id'] == asset_id), key=lambda u: u['start']):
            if u.get('bed') == 'bites':
                eaten = True
            elif u['kind'] == 'speech' and CTA.search(u['text']):
                u['intro_anchor'] = u['named'] = True
            elif u['kind'] == 'speech' and 'score' in u['labels']:   # 점수를 말하면 다음 제품
                if found:
                    found['intro_anchor'] = found['named'] = True
                found, eaten = None, False
            elif (u['kind'] == 'speech' and not eaten and _said(u) <= 5 and NAME_END.search(u['text']) and len(u['text'].split()) >= 2
                  and not set(u['labels']) & {'taste', 'pro', 'con', 'question', 'conclusion', 'repurchase'}):
                found = u


def _bite_bed(kept, assets, frames_by_asset, rules):
    """맛 평가 소리 아래에 같은 제품의 겹친 단면 → 먹는 컷들을 촬영 순서대로 깐다. (남은 단위, 깐 컷 수, 재료 단위)

    먹는 구간(첫 입~마지막 입)을 컷 수만큼 고르게 나누고, 칸마다 가장 먹는 장면 같은 순간을 하나씩 쓴다. 그래서 같은 장면이
    두 번 나오지 않고 빵이 점점 줄어드는 순서가 지켜진다. 컷은 단어가 시작하는 곳에서 바꾼다(자막도 같은 자리에서 바뀐다).
    """
    pool = [u for u in kept if u.get('bed')]
    if not pool:
        return kept, 0, []
    words = {a['id']: [float(w['start']) for w in a['analysis'].get('words', [])] for a in assets}
    shot = BED_SHOT * rules.get('playback', 1.)
    count, lonely = 0, []
    for asset_id in {u['asset_id'] for u in pool}:
        blocks, scored = [[]], False
        for u in sorted((u for u in kept if u['asset_id'] == asset_id), key=lambda u: u['start']):
            is_score = u['kind'] == 'speech' and 'score' in u['labels']
            if scored and not is_score:   # 점수를 말하면 다음 제품이다
                blocks.append([])
            scored = is_score
            blocks[-1].append(u)
        frames = frames_by_asset.get(asset_id, [])
        for block in blocks:
            footage = [u for u in block if u.get('bed')]
            if not footage:
                continue
            first = footage[0]['start']
            talk = [u for u in block if u['kind'] == 'speech' and u['start'] >= first - .01
                    and not set(u['labels']) & BED_FACE and not u.get('named') and not u.get('overlay') and not u.get('montage')]
            if not talk:
                lonely += footage
                continue
            hold = next((u for u in footage if u['bed'] == 'hold'), None)
            slots = []   # (단위, 소리 시작, 소리 끝, 단면인지)
            for u in talk:
                a, n = u['start'], max(1, round((u['end'] - u['start']) / shot))
                edges = [a]
                if hold and not slots and u['end'] - a > hold['end'] - hold['start'] + .3:
                    edges.append(a + hold['end'] - hold['start'])
                step = (u['end'] - edges[-1]) / n
                for k in range(1, n):
                    want = edges[-1] + step
                    near = min((t for t in words[asset_id] if edges[-1] + .35 < t < u['end'] - .35), key=lambda t: abs(t - want), default=want)
                    want = near if abs(near - want) < .4 else want
                    if want < u['end'] - .3:
                        edges.append(want)
                edges.append(u['end'])
                for x, y in zip(edges, edges[1:]):
                    slots.append((u, x, y, bool(hold) and not slots and y - x <= hold['end'] - hold['start'] + .05))
            sessions = [(u['start'], u['end']) for u in footage if u['bed'] == 'bites']
            total, m = sum(b - a for a, b in sessions), sum(not s[3] for s in slots)
            spots, k, used = {}, 0, -1.
            for i, (u, x, y, is_hold) in enumerate(slots):
                need = y - x
                if is_hold:
                    spots[i] = (hold['start'], 'crosssection')
                    continue
                at, k = total * k / m, k + 1
                for a, b in sessions:
                    if at < b - a:
                        lo, hi = max(a + at, used), min(b, a + at + total / m) - need
                        best = _best_moment(frames, lo, hi, ('eating',)) if hi > lo else None
                        v = min(max(lo, (best - .3) if best is not None else lo), b - need)
                        if v >= max(a, used) - 1e-6:   # 남은 먹는 장면이 모자라면 되풀이하지 않고 얼굴로 둔다
                            spots[i], used = (v, 'eating'), v + need
                        break
                    at -= b - a
            for u in talk:
                laid = []
                for i, (owner, x, y, _) in enumerate(slots):
                    if owner is not u:
                        continue
                    if i not in spots:
                        break
                    laid.append((x, y, spots[i][0], spots[i][1], asset_id))
                if laid:
                    u['montage'], u['bed_laid'] = laid, True
                    count += len(laid)
    for u in lonely:   # 깔 맛 평가가 없는 제품: 단면은 그대로, 먹는 구간은 가장 잘 보이는 한입만
        if u['bed'] == 'bites':
            t = _best_moment(frames_by_asset.get(u['asset_id'], []), u['start'], u['end'], ('eating',))
            a = max(u['start'], min((t if t is not None else u['start'] + .5) - .5, u['end'] - 2.))
            u.update(start=a, end=min(u['end'], a + 2.), bite=True)
        u.pop('bed')
    used_pool = [u for u in pool if u.get('bed')]
    for u in used_pool:
        u['overlaid'] = True
    return [u for u in kept if not u.get('bed')], count, used_pool


BITE_GAP = 12.     # 맛 평가 앞에서 이만큼 말이 없고 그 사이 '먹기' 장면이 보이면 시식으로 본다
BITE_GAP_BLIND = 20.   # '먹기' 장면을 못 찾았을 때는 더 오래 말이 없어야 시식으로 본다
BITE_SHOW = (.4, 2.)   # 먹는 장면(시각 모델 '먹기' 프레임) 앞·뒤로 보여 줄 길이(이 화면 위에 소감 목소리가 나온다)
BITE_BLIND = 1.8   # '먹기' 장면을 못 찾았을 때 말하기 직전 씹는 화면 길이


def _add_bites(units, sentences, frames, voice, asset, duration):
    """시식 나레이션: 한동안 말없이 먹은 뒤 맛을 말하는 곳마다, 먹는 화면 위에 그 소감 목소리를 깐다.

    1122 원본에서 실제로 본 문제: 먹는 장면이 전부 빠져서 먹방 장면이 통으로 사라졌다. 그렇다고 말없이 먹는 장면을
    따로 넣으면 지루하다(사용자 피드백 2026-11-22: '먹방 장면은 지루하니까 먹방 중이거나 먹방 후에 소감 ... 나레이션을 넣음').
    그래서 먹는 순간(첫 한입)의 화면을 소감 발화 앞부분에 얹고(소리는 소감 그대로), 남은 말은 얼굴 화면으로 돌아온다.
    제품을 들고 설명하거나 화면을 보며 설명하는 말은 원래 화면 그대로 둔다(여기서 다루지 않음).
    """
    eats = sorted(r['start'] for r in frames if 'eating' in (r.get('tags') or {}))
    spoken = sorted((s['voice'][0] if s.get('voice') else s['start'], s['voice'][1] if s.get('voice') else s['end']) for s in sentences)
    speech_units = [u for u in units if u['kind'] == 'speech']
    shown = []
    for u in speech_units:
        if u['drop'] or not set(u['labels']) & {'taste', 'pro', 'con'} or set(u['labels']) & INTRO_LABELS:
            continue
        s0 = u['speech_start']
        quiet_from = max([b for a, b in spoken if b <= s0 - .05] + [b for a, b in voice if b <= s0 - .05] + [0.])
        eat = [t for t in eats if quiet_from + .5 <= t <= s0 - .5]
        if not eat:   # '먹기' 태그가 없어도 그 쉬는 동안 가장 먹는 장면 같은 순간(시각 모델 점수 최대)을 쓴다
            best = _best_moment(frames, quiet_from + .5, s0 - .5, ('eating',))
            eat = [best] if best is not None else []
        if s0 - quiet_from < (BITE_GAP if eat else BITE_GAP_BLIND):
            continue
        if eat:
            t = eat[-1]   # 말하기 전 마지막으로 먹은 순간
            a, b = max(quiet_from + .3, t - BITE_SHOW[0]), min(t + BITE_SHOW[1], u['start'])
        else:
            a, b = max(quiet_from + .3, u['start'] - .3 - BITE_BLIND), u['start'] - .3
        talk = u['end'] - u['start']
        if b - a < .6 or talk < .6:
            continue
        take = min(b - a, talk)
        u['overlay'] = {'start': a, 'end': a + take, 'role': 'eating', 'narration': True}
        u['after_bite'] = True   # 다른 시식 컷을 또 얹지 않고, 후킹 몽타주로도 쓰지 않는다
        shown.append((a, a + take))
    # 나레이션 화면으로 쓴 먹는 장면은 따로 넣지 않는다(같은 장면이 두 번 나오지 않게)
    return [u for u in units if u['kind'] != 'visual' or not any(u['start'] < y and u['end'] > x for x, y in shown)]


def _best_moment(frames, a, b, keys, avoid=(), near=3.):
    """a~b초 사이 장면 중 시각 모델 점수(keys 합)가 가장 높은 순간. 점수 기록이 없으면 None.

    말하는 원본의 '먹기' 태그는 드물다(1123 원본 20분 중 17장면). 그래도 말없이 먹는 구간 안에서 점수가 가장 높은 장면은
    사용자가 직접 고른 먹방 컷과 맞았다(먹기 최대 250·496·1192초 ↔ 직접 편집 246·487·1188초,
    들고 보여 주기+속 최대 253·491·771초 ↔ 254·493·771초).
    """
    rows = [r for r in frames if a <= r['start'] <= b and r.get('similarities')
            and all(abs(r['start'] - t) > near for t in avoid)]
    if not rows:
        return None
    return max(rows, key=lambda r: sum(r['similarities'].get(k, 0) for k in keys))['start']


EAT_SESSION = 8.   # 말없이 이만큼 이어지면 먹는 구간으로 본다


def _eating_moments(asset, frames):
    """말하는 원본의 말없는 먹는 구간마다 '한입 먹는 순간'과 '먹은 단면을 카메라에 보여 주는 순간'을 하나씩 고른다.

    사용자 직접 편집본 1123: 맛 평가와 총평 말 위에 이런 먹방 컷(0.5~1.5초)을 자주 얹었다(62초 중 약 14번).
    이전 자동 편집은 '먹기' 태그가 붙은 장면만 써서 먹방 모습이 거의 안 나왔다(사용자: '먹방 모습이 사라짐').
    """
    spoken = sorted((float(w['start']), float(w['end'])) for w in asset['analysis'].get('words', []))
    if not spoken or not frames:
        return []
    moments = []
    edges = [(0., spoken[0][0])] + [(spoken[i][1], spoken[i + 1][0]) for i in range(len(spoken) - 1)]
    for a, b in edges:
        if b - a < EAT_SESSION:
            continue
        show = _best_moment(frames, a + .5, b - .5, ('holding', 'cream', 'crosssection'))
        bite = _best_moment(frames, a + .5, b - .5, ('eating',), [show] if show is not None else [])
        for t, role in ((bite, 'eating'), (show, 'crosssection')):
            if t is not None:
                moments.append({'kind': 'visual', 'asset_id': asset['id'], 'filename': asset.get('name', ''), 'start': max(a, t - .6),
                                'end': min(b, t + .8), 'role': role, 'labels': [role], 'visual_roles': [role], 'text': '',
                                'review': [], 'drop': None, 'eating_moment': True})
    return sorted(moments, key=lambda m: m['start'])


def _mark_wrapup(units):
    """여러 제품 리뷰에서 마지막 점수 뒤 말 = 전체 총평(먹어 본 소감·아쉬운 점·제일 맛있던 것·질문).

    사용자 직접 편집본 1123(원본과 소리 대조): 마지막 점수 뒤 '네 가지 다 먹어봤는데 맛은 있거든요? … 편의점 네 군데를
    돌아서 사야 된다는 게 별로 … 묶어서 판매해 주세요 … 제일 맛있었던 건 소금우유 … 여러분은?'을 거의 다 썼다(약 25초).
    이전 자동 편집은 이 말들을 '일반 발화'로 보고 길이 때문에 전부 뺐다.
    """
    by_asset = {}
    for u in units:
        if u['kind'] == 'speech':
            by_asset.setdefault(u['asset_id'], []).append(u)
    for items in by_asset.values():
        scores = [u for u in items if 'score' in u['labels']]
        if len(scores) < 2:
            continue
        last = max(u['speech_end'] for u in scores)
        for u in items:
            if u['speech_start'] > last and not u['drop'] and not set(u['labels']) & MUST_KEEP:
                u['labels'] = ['wrapup'] + [l for l in u['labels'] if l != 'chat']
                u['role'] = 'wrapup'


# ------------------------------------------------------------------- 메인 계획
def plan(assets, rules, frames_by_asset=None, evidence=None, fps=30, check=lambda: None):
    """assets: 영상 원본 리스트(분석 포함). 반환: clips, report."""
    frames_by_asset = frames_by_asset or {}
    evidence = evidence or {}
    style = STYLES[rules['style']]
    target_min, target_max = (round(t * rules.get('playback', 1), 1) for t in rules['target'])   # 원본 기준 분량
    units, removed, notes = [], [], []
    for asset in assets:
        check()
        if not asset['metadata'].get('has_video', True):
            continue
        if not asset['analysis'].get('words') and not frames_by_asset.get(asset['id']):
            notes.append(f'{asset["name"]}: 음성·장면 분석 결과가 없어 자동 선택하지 못했어요. 원본 전체를 유지합니다.')
            d = asset['metadata']['duration']
            units.append({'kind': 'whole', 'asset_id': asset['id'], 'filename': asset['name'], 'start': 0., 'end': d,
                          'role': 'unanalyzed', 'labels': [], 'visual_roles': [], 'text': '', 'drop': None,
                          'review': ['분석 없음 · 직접 확인']})
            continue
        units += _units_for_asset(asset, frames_by_asset.get(asset['id'], []), evidence, rules, notes)
    _mark_wrapup(units)

    stray = stray_fragments(units)
    conti_lines = rules.get('conti_lines') or []
    kept = []
    for u in units:
        if u['kind'] == 'speech' and not u['drop'] and conti_lines:
            u['conti'] = conti_line_index(u['text'], conti_lines)
        if not u['drop'] and id(u) in stray and u.get('conti') is None:
            u['drop'] = stray[id(u)]
        if u['drop']:
            removed.append({'asset_id': u['asset_id'], 'filename': u['filename'], 'start': u['start'], 'end': u['end'],
                            'reason_code': u['drop'][0], 'reason': u['drop'][1], 'text': u['text']})
            continue
        if u['kind'] == 'speech' and u['mistake'] and 'retake' in rules['drop'] and not any(
                l in u['labels'] for l in ['taste', 'conclusion', 'repurchase', 'price']):
            removed.append({'asset_id': u['asset_id'], 'filename': u['filename'], 'start': u['start'], 'end': u['end'],
                            'reason_code': 'prep', 'reason': '촬영 지시·준비 발화', 'text': u['text']})
            continue
        if u['kind'] == 'speech' and u['labels'] == ['chat'] and 'taste' in rules['keep'] and rules['style'] != 'oneshot':
            # 후녹음 나레이션 유형은 촬영 중 잡담을 기본으로 쓰지 않음(원음은 앰비언트)
            pass
        if u.get('trimmed_tail'):
            a, b = u['trimmed_tail']
            removed.append({'asset_id': u['asset_id'], 'filename': u['filename'], 'start': a, 'end': b,
                            'reason_code': 'long_visual', 'reason': '말 없는 보존 장면이 길어 앞부분만 유지', 'text': ''})
        kept.append(u)

    # 첫 의미 있는 단위 이전의 준비 구간 삭제 사유 기록
    for asset in assets:
        mine = [u for u in kept if u['asset_id'] == asset['id'] and u['kind'] != 'whole']
        if mine and 'prep' in rules['drop']:
            first = min(u['start'] for u in mine)
            done = [(r['start'], r['end']) for r in removed if r['asset_id'] == asset['id'] and r['end'] <= first + .001]
            for a, b in _subtract([0., first], done):
                if b - a >= .3:
                    removed.append({'asset_id': asset['id'], 'filename': asset['name'], 'start': a, 'end': b,
                                    'reason_code': 'prep', 'reason': '첫 발화·보존 장면 이전(촬영 준비/대기)', 'text': ''})

    # 겹치는 단위 정리: 패딩끼리만 겹치므로 두 발화 사이의 중간점에서 나눈다(발화 자체는 보존).
    # 말 없는 장면이 문장 앞뒤 여유(말끝)와 겹치면 장면 쪽을 줄인다(말끝 보존, 같은 소리 두 번 재생 방지).
    kept.sort(key=lambda u: (u['asset_id'], u['start']))
    for a, b in zip(kept, kept[1:]):
        if a['asset_id'] == b['asset_id'] and b['start'] < a['end']:
            if a['kind'] == 'speech' and b['kind'] == 'visual':
                b['start'] = min(a['end'], b['end'])
            elif a['kind'] == 'visual' and b['kind'] == 'speech':
                a['end'] = max(b['start'], a['start'])
            else:
                floor = a.get('speech_end', a['start'])
                ceil = b.get('speech_start', b['end'])
                mid = min(max((a['end'] + b['start']) / 2, floor), ceil)
                a['end'], b['start'] = mid, mid
    kept = [u for u in kept if u['end'] - u['start'] >= (.3 if u['kind'] == 'visual' else 1 / fps)]
    # 한 단위가 다른 단위 안에 통째로 들어간 경우(인식 시간이 겹친 문장 등)도 정리: 앞 단위가 끝난 뒤부터만 쓴다.
    tidy, last = [], {}
    for u in kept:
        end = last.get(u['asset_id'], -1.)
        if u['start'] < end:
            if u['end'] <= end + 1 / fps:
                continue
            u['start'] = end
        last[u['asset_id']] = max(end, u['end'])
        tidy.append(u)
    kept = tidy

    # 목표 길이: 낮은 우선순위부터 제외. 필수(결론)·문장 중간은 절대 자르지 않음.
    def length(u):
        cut = sum(c1 - c0 for c0, c1 in u.get('pauses', []) if u['start'] < c0 < c1 < u['end'])
        return u['end'] - u['start'] - cut

    def total(items):
        return sum(length(u) for u in items if not u.get('bed'))   # 맛 평가 아래에 깔 화면은 길이를 차지하지 않는다

    def budget(items):   # 목표 길이와 견주는 길이: 통째로 넣은 먹방은 뺀다(사용자가 먹방을 다 넣으라고 했다)
        return sum(length(u) for u in items if not u.get('whole_bite') and not u.get('bed'))

    def score(u):
        if u['kind'] == 'speech':
            s = sentence_score(u)
            if u['review']:
                s -= .5
            # 완성본 1123에서 사용자가 남긴 평가 = 자기 취향·이유가 담긴 문장("저는 크런키한 식감이 좋더라고요",
            # "진짜 꿀이랑 배맛이 너무 잘 나는데요?", "묶어서 판매해주세요"). 뺀 문장 = "맛있다." 같은 두세 단어 감탄.
            # 영상 콘티 [실제 반응] 단서(커스터드·짠맛·호지차 향·꿀맛 …)가 든 평가는 남긴다.
            if set(u['labels']) & {'taste', 'pro', 'con'} and any(w in u['text'] for ws in (rules.get('conti_hints') or {}).values() for w in ws):
                s += 1.5
            if set(u['labels']) & {'taste', 'pro', 'con'}:
                if OPINION.search(u['text']):
                    s += 1.5
                elif len(u['text'].split()) <= 2:
                    s -= 1.5
            return s + after_bite.get(id(u), 0)
        return VISUAL_WEIGHT.get(u['role'], 1) if u['role'] in rules['keep'] else 1

    after_bite = _after_bite(kept) if rules.get('bite_bed') else {}
    warnings = []
    hook_unit = None
    laid_units = []
    scene_mode = False
    if rules.get('scenes'):
        placed, scene_warn, found = assign_scenes(kept, rules, rules.get('scene_hits'))
        if found and found >= max(1, len(rules['scenes']) // 2):
            kept, scene_mode = placed, True
            warnings += scene_warn
            notes.append(f'지시문의 남길 장면 {len(rules["scenes"])}개 중 {found}개를 찾아 그 순서대로 배치했어요.')
        else:
            warnings.append('지시문의 남길 장면을 절반 이상 찾지 못해 일반 자동 편집으로 만들었어요. 장면 묘사를 더 구체적으로 써 주세요.')
            warnings += scene_warn
    # 먹방이 아닌 유형(브이로그 등)도 '먹는 화면 위에만 소감 나레이션' 규칙이면 먹는 컷을 맛 평가 말 위에 얹는다. 깔 먹는 컷(bed)이 있으면 _bite_bed가 한다.
    if (rules.get('overlay_eating', True) or rules.get('face_talk')) and not scene_mode and not any(u.get('bed') == 'bites' for u in kept):
        moments = [m for a in assets if a['analysis'].get('words') for m in _eating_moments(a, frames_by_asset.get(a['id'], []))]
        kept, overlaid, laid_units = overlay_eating(kept, extra=moments, eating_only=rules.get('face_talk', False))
        if overlaid:
            notes.append(f'맛 평가 {overlaid}곳에 먹는·단면 화면을 얹었어요(소리는 평가 발화 그대로). 타임라인에서 확인하세요.')
    if rules.get('face_talk') and rules.get('no_silence') and not scene_mode:
        # 사용자 규칙 '먹는 화면 위에만 소감 나레이션' + 무음 삭제: 소감 말 위에 얹지 못한 말없는 씹는 컷은 따로 넣지 않는다.
        # 퐁신당 1206: 1초짜리 말없는 시식 컷 16개가 단독으로 남아 편집이 뚝뚝 끊겼다(사용자: '무음').
        silent = [u for u in kept if u['kind'] == 'visual' and u['role'] == 'eating' and not u.get('bite') and not u.get('montage') and not u.get('bed')]
        for u in silent:
            kept.remove(u)
            removed.append({'asset_id': u['asset_id'], 'filename': u['filename'], 'start': u['start'], 'end': u['end'],
                            'reason_code': 'silence', 'reason': '말없는 먹는 컷: 소감 말 위에만 얹고 따로 넣지 않음', 'text': ''})
        if silent:
            notes.append(f'소감 말 위에 얹지 못한 말없는 먹는 컷 {len(silent)}개는 무음이라 뺐어요.')
    if rules.get('bite_bed') and not scene_mode:
        _anchor_names(kept)
        kept, extra = _anchor_hook(kept)
        removed += [{'asset_id': u['asset_id'], 'filename': u['filename'], 'start': u['start'], 'end': u['end'], 'reason_code': 'hook',
                     'reason': '후킹은 첫 질문과 마지막 한 문장만 남김', 'text': u['text']} for u in extra]
    if budget(kept) > target_max and not rules.get('no_trim') and not scene_mode:
        # 시식 장면(먹는 순간·표정 반응)은 음성이 없어도 길이 때문에 빼지 않는다(지침: 음성이 없다는 이유만으로 삭제하지 마).
        # 제품마다 처음 들고 설명한 말도 남긴다(소개 → 시식 → 평가 → 점수 구성. '먹방만 넣으면 안 된다').
        if not after_bite:   # 먹는 컷을 까는 편집은 이름(_anchor_names)과 제품마다 소감 하나를 따로 지킨다
            _anchor_product_intros(kept)
        # 영상 콘티에 적어 둔 대사(후킹 첫 줄·마지막 댓글 질문 등)를 실제로 말했다면 길이 때문에 빼지 않는다.
        # 퐁신당 1206: 콘티 첫 줄 후킹과 마지막 질문이 '우선순위 낮은 일반 발화'로 빠지고 1초짜리 조각만 남았다.
        order = sorted((u for u in kept if not (set(u['labels']) & MUST_KEEP) and not u.get('bite') and not u.get('after_bite')
                        and not u.get('intro_anchor') and not u.get('bed') and u.get('conti') is None), key=lambda u: (score(u), -length(u)))
        # 말이 이어지는 문장 묶음(끝나지 않은 문장 + 바로 뒤 이어지는 문장)은 같이 빼거나 같이 남긴다.
        # 1122 예시: '먹으면 순식간에 사라지고 / 편의점 네 군데가'까지만 남고 '돌아서 구매해야 된다는 게 별로였던 것 같고'가
        # 빠져 말이 중간에 끊겼다(사용자: '중간중간 끊겨있다니깐').
        speech = sorted((x for x in kept if x['kind'] == 'speech'), key=lambda x: (x['asset_id'], x['start']))
        thought = {id(x): [x] for x in speech}
        for x, y in zip(speech, speech[1:]):
            if x['asset_id'] == y['asset_id'] and not x.get('complete', True) and y['start'] - x['end'] < 4:
                group = thought[id(x)] + [z for z in thought[id(y)] if z not in thought[id(x)]]
                for z in group:
                    thought[id(z)] = group
        if after_bite:   # 이어진 말은 가장 중요한 문장의 점수로 함께 판단한다('너무 짜거나 느끼해질 수가 있는데 / 피클이 그걸 잡아주는 것 같고요')
            order.sort(key=lambda u: (max(score(z) for z in thought.get(id(u), [u])), -length(u)))
        for u in order:
            if budget(kept) <= target_max:
                break
            if u not in kept:
                continue
            group = thought.get(id(u), [u])
            if after_bite and any(after_bite.get(id(z), 0) > 0 for z in group) and not any(
                    x is not z and x not in group and after_bite.get(id(x), 0) > 0 and x.get('taste_of') == z.get('taste_of') for x in kept for z in group):
                continue   # 제품마다 먹어 본 소감 하나는 남긴다
            if any(set(z['labels']) & MUST_KEEP or z.get('bite') or z.get('after_bite') or z.get('intro_anchor') or z.get('conti') is not None for z in group):
                continue
            for z in group:
                if z not in kept:
                    continue
                kept.remove(z)
                removed.append({'asset_id': z['asset_id'], 'filename': z['filename'], 'start': z['start'], 'end': z['end'],
                                'reason_code': 'length', 'reason': f'목표 길이 {target_max}초 초과 · 우선순위 낮은 {LABEL_KO.get(z["role"], ROLE_LABEL.get(z["role"], z["role"]))}',
                                'text': z['text']})
        if budget(kept) > target_max:
            warnings.append(f'보존해야 할 결론·문장을 자르지 않아 목표 {target_max}초를 {budget(kept) - target_max:.1f}초 넘겼어요.')
    if scene_mode and total(kept) > target_max:
        warnings.append(f'지시문 장면을 모두 넣어 목표 {target_max}초를 {total(kept) - target_max:.1f}초 넘겼어요. 먼저 줄일 장면을 확인하세요.')
    if total(kept) < target_min and not rules.get('no_trim'):
        warnings.append(f'편집본이 목표 최소 {target_min}초보다 {target_min - total(kept):.1f}초 짧아요. 원본에 쓸 만한 구간이 부족합니다(억지로 늘리지 않았어요).')

    bites = [u for u in kept if u.get('whole_bite')]
    if bites:
        notes.append(f'말없이 먹는 구간 {len(bites)}곳(원본 {sum(length(u) for u in bites):.0f}초)을 첫 입부터 마지막 입까지 통째로 넣었어요. 목표 길이 계산에서는 뺐어요.')
    holds = [u for u in kept if u.get('hold') and not u.get('bed')]
    if holds:
        notes.append(f'두 쪽 겹친 단면 {len(holds)}곳을 원래 장면 그대로 {rules["hold_crosssection"]:g}초씩 넣었어요.')
    # 순서: 기본은 촬영 순서(원본 업로드 순 → 시간 순). 필요한 경우에만 후킹·제품 묶기.
    asset_order = {a['id']: i for i, a in enumerate(assets)}
    if not scene_mode:
        kept.sort(key=lambda u: (asset_order.get(u['asset_id'], 0), u['start']))
    moved = []
    first_line = [u for u in kept if u['kind'] == 'speech' and u.get('conti') == 0]
    if first_line and not scene_mode:
        # 콘티 첫 줄(후킹 대사)을 말했으면 그 말로 시작한다(다른 문장을 앞으로 옮기지 않음).
        hook_unit = first_line[0]
        for u in reversed(first_line):
            kept.insert(0, kept.pop(kept.index(u)))
        if kept.index(hook_unit) != 0 or any(u['start'] < hook_unit['start'] for u in kept if u not in first_line and u['kind'] == 'speech'):
            moved.append({'text': hook_unit['text'], 'reason': '영상 콘티 첫 줄(후킹 대사)로 시작'})
    elif rules['hook'] == 'speech' and len(kept) > 3 and not scene_mode:
        hook_unit = _pick_hook(kept)
        if hook_unit:
            idx = kept.index(hook_unit)
            if idx > 0:
                kept.insert(0, kept.pop(idx))
                moved.append({'text': hook_unit['text'], 'reason': '실제 발화의 핵심 질문·평가로 시작(문장 단독으로 의미 유지 확인)'})
    elif rules['hook'] == 'speech' or rules['hook'] == 'visual':
        pass
    if rules['group_products'] and not scene_mode:
        kept, group_notes = _group_by_product(kept)
        warnings += group_notes

    # 필수 요소 점검: 없으면 '없음'으로 보고(만들어 넣지 않음)
    missing = []
    have = {l for u in kept for l in u['labels']}
    if ({'conclusion', 'repurchase'} & rules['keep']) and not ({'conclusion', 'repurchase'} & have) and rules['style'] in ('oneshot', 'product_mukbang', 'cook_mukbang', 'restaurant'):
        missing.append('실제로 말한 결론·재구매 의사를 찾지 못했어요. 추가하지 않았습니다.')
    if 'packaging' in rules['keep'] and 'packaging' not in have and not any('packaging' in u['visual_roles'] for u in kept) and rules['style'] not in ('vlog', 'event'):
        missing.append('제품·포장이 보이는 장면 후보를 찾지 못했어요.')
    if 'eating' in rules['keep'] and not any(('eating' in u['labels']) or ('eating' in u['visual_roles']) for u in kept) and rules['style'] in ('oneshot', 'product_mukbang', 'cook_mukbang', 'restaurant'):
        missing.append('먹는 장면 후보를 찾지 못했어요.')

    names = auto_products(kept) if rules.get('bites') and not scene_mode else {}
    if names:
        for u, k in _product_blocks(kept):
            if k in names and not u.get('product'):
                u['auto_product'] = names[k][0]
    broll = _detail_shots(assets, frames_by_asset, evidence, names) if rules.get('bites') and not scene_mode else []
    order = [names[k][0] for k in sorted(names)]
    # 후 나레이션 자리가 있으면 제품별 첫 컷(상자)을 그 자리에 쓰고, 나머지를 설명 발화에 쓴다(한 컷은 한 번만).
    allow = DESCRIBE_LABELS if rules.get('face_talk') else DETAIL_LABELS
    story = _storyboard(broll, order, _detail_wants(kept, allow), 1) if broll and rules.get('post_narration') else None
    # 첫 장면을 먼저 정한다(사용자 편집본 1123: 첫 장면은 제품 여러 개를 함께 들어 보이는 컷). 그다음 제품별 디테일 컷.
    # 영상 콘티 첫 줄들이 원본에 없는 나레이션이면 그 읽는 길이(배속 전 원본 기준)만큼 채운다.
    slot_len = min(20., max(6., rules['narration_seconds'] * rules.get('playback', 1))) if rules.get('narration_seconds') else 11.
    slot = _opening_slot(broll, order, fps, length=slot_len, story=story) if rules.get('post_narration') and broll and not scene_mode else []
    if slot:
        notes.append(f'첫 {sum(u["end"] - u["start"] for u in slot):.0f}초(원본 기준)는 후 나레이션 자리예요: 제품 모아 보여 주기·상자·단면 컷 {len(slot)}개(원본 소리). 캡컷에서 나레이션을 녹음해 얹으세요.')
    if not slot and rules.get('hook_montage', True) and not rules.get('face_talk') and not scene_mode and kept and kept[0]['kind'] == 'speech' and not kept[0].get('overlay'):
        pieces = _opening_lineup(kept[0], broll, fps) if broll else []
        if pieces:
            kept[0]['montage'] = pieces
            notes.append(f'첫 멘트 아래에 제품 여러 개를 들어 보이는 컷 {len(pieces)}개를 이어 붙였어요(직접 편집본 1123 방식).')
    if broll and not rules.get('talk_on_own_shot'):   # face_talk면 제품 설명 발화에만 끼운다(맛·점수·총평은 얼굴)
        laid = _overlay_details([u for u in kept if not u.get('montage')], broll, story, allow)
        if laid:
            notes.append(f'제품 설명 발화 위에 따로 찍은 같은 제품 디테일 컷 {laid}개를 얹었어요(소리는 발화 그대로). 제품마다 촬영 구간 처음·가운데·끝에서 서로 다른 장면으로 골랐어요.')
    kept = slot + kept
    again = _drop_repeats(kept)
    if again:
        notes.append(f'같은 장면이 두 번 나오지 않게 겹치는 얹은 화면 {again}개를 뺐어요(그 자리는 원래 화면).')
    kept = _cut_pauses(kept)   # 문장 안 긴 쉼 줄이기(해석 영상은 모든 쉼, 그 외는 0.5초 넘는 쉼)
    if rules.get('bite_bed'):
        kept = [u for u in kept if u.get('piece') is None or u['end'] - u['start'] >= SPLINTER]   # 쉼 사이에 남은 숨소리 조각
        kept, laid, used = _bite_bed(kept, assets, frames_by_asset, rules)
        laid_units += used
        if laid:
            notes.append(f'맛 평가 소리 아래에 겹친 단면·먹는 컷 {laid}개를 촬영 순서대로 깔았어요(이름·점수·총평은 얼굴). 말없이 먹는 장면은 따로 넣지 않았어요.')
    if rules['style'] == 'product_mukbang' and not rules.get('flip'):
        notes.append("포장지 글씨가 거꾸로 보이는 셀카 원본이면 도구 줄의 '⇋ 좌우반전'을 누르세요(전체에 적용돼요).")
    clips = _merge_clips(kept, assets, rules, fps)
    overlays = []
    for o in rules.get('overlays', []):
        o = dict(o)
        if o['kind'] == 'emphasis' and clips:
            o['anchor'] = {'asset_id': clips[0]['asset_id'], 'src': clips[0]['start']}
        elif o['kind'] == 'name':
            want = o.get('subject', [])[:1]   # '부스'·'현장' 같은 일반 단어 말고 이름 자체로 찾는다
            hit = next((u for u in kept if want and any(t in canonical_ko(u.get('text', '')) for t in want)), None)
            if not hit and scene_mode:
                sc = next((s for s in rules['scenes'] if any(t in s['text'] for t in want)), None)
                hit = next((u for u in kept if sc and u.get('scene') == sc['n']), None)
            if hit:
                o['anchor'] = {'asset_id': hit['asset_id'], 'src': hit['start']}
            else:
                warnings.append(f'표기 "{o["text"]}"를 넣을 위치를 찾지 못했어요. 캡컷에서 직접 넣어 주세요.')
        overlays.append(o)
    review_items = [{'filename': u['filename'], 'start': u['start'], 'end': u['end'], 'role': u['role'],
                     'review': u['review'] + (u.get('product', {}).get('uncertain', []) if u.get('product', {}).get('status') == '확인 필요' else [])}
                    for u in kept if u['review'] or u.get('product', {}).get('status') == '확인 필요']
    return {'clips': clips, 'units': [_public(u) for u in kept] + [_public(u) for u in laid_units], 'removed': sorted(removed, key=lambda r: (r['filename'], r['start'])),
            'moved': moved, 'warnings': warnings + notes, 'missing': missing, 'review': review_items,
            'seconds': round(total(kept), 3), 'target': list(rules['target']), 'style': rules['style'],
            'applied': rules['applied'], 'unapplied': rules['unapplied'], 'overlays': overlays}


INTRO_LABELS = {'describe', 'intro', 'compare'}
OPINION = re.compile(r'저는|제가|진짜|너무|제일|좋더라|좋아하|괜찮겠|해\s*주세요|했으면|아쉬|궁금')
CONTENT = re.compile(r'들어[가갔있간]|코팅|필링|토핑|크림|칩|시럽|함량|겉은|안에는|속에는')


def _anchor_product_intros(kept):
    """제품 구간(점수 발화로 끝남)마다 제품을 소개한 말과 구성을 설명한 말 하나를 표시한다. 길이 맞추기에서 빼지 않는다.

    1122 원본: "먼저 CU 소금우유는 … 필링까지 캐러멜칩이 들어갔다는데", "마지막은 세븐일레븐의 크림브륄레인데 … 카라멜칩이 들어있고"
    같은 제품 소개가 전부 빠지고 먹방만 남았다(사용자: '먹방만 넣으면 안 된다').
    - 소개: 구간의 첫 소개·설명 문장 + 4초 안에 이어 말한 조각(합 5초까지, 제품 이름이 잘리지 않게)
    - 구성 설명: 구간 안에서 재료·구성 단어가 가장 많은 문장 하나(같으면 짧은 것)
    마지막 점수 뒤(마무리 잡담)에는 표시하지 않는다.
    """
    def spoken(u):   # 문장 안 긴 쉼은 잘리므로 뺀 길이
        return u['end'] - u['start'] - sum(b - a for a, b in u.get('pauses', []) if u['start'] < a < b < u['end'])
    speech = sorted((u for u in kept if u['kind'] == 'speech'), key=lambda u: (u['asset_id'], u['start']))
    segments, cur = [], []
    for u in speech:
        if cur and cur[-1]['asset_id'] != u['asset_id']:
            segments.append((cur, False))
            cur = []
        cur.append(u)
        if 'score' in u['labels']:
            segments.append((cur, True))
            cur = []
    for seg, scored in segments:
        if not scored:
            continue
        intro = [u for u in seg if set(u['labels']) & INTRO_LABELS]
        if not intro:
            continue
        chain = [intro[0]]
        for u in intro[1:]:
            if u['speech_start'] - chain[-1]['speech_end'] > 4 or sum(map(spoken, chain)) + spoken(u) > 5:
                break
            chain.append(u)
        rest = [u for u in intro if u not in chain and CONTENT.search(u['text'])]
        if rest:
            chain.append(max(rest, key=lambda u: (len(CONTENT.findall(u['text'])), -spoken(u))))
        for u in chain:
            u['intro_anchor'] = True


def _public(u):
    out = {k: u.get(k) for k in ['kind', 'asset_id', 'filename', 'start', 'end', 'role', 'labels', 'text', 'review', 'visual_roles',
                                  'confidence', 'negated', 'numbers', 'product']}
    out['role_label'] = LABEL_KO.get(u['role']) or ROLE_LABEL.get(u['role'], u['role'])
    out['reason'] = _reason(u)
    out['status'] = '확인 필요' if u['review'] or u.get('product', {}).get('status') == '확인 필요' else '자동 선택'
    return out


def _reason(u):
    if u['kind'] == 'speech':
        text = ', '.join(LABEL_KO.get(l, l) for l in u['labels'])
        extra = f' · 화면: {", ".join(ROLE_LABEL.get(r, r) for r in u["visual_roles"])}' if u['visual_roles'] else ''
        return f'실제 발화({text}){extra}'
    if u.get('opening_slot'):
        return f'후 나레이션 자리 · {ROLE_LABEL.get(u["role"], u["role"])} 컷(캡컷에서 나레이션 녹음)'
    if u.get('whole_bite'):
        return '먹방 · 첫 입부터 마지막 입까지 통째로(씹는 소리 그대로)'
    if u.get('hold'):
        return '두 쪽 겹친 단면 · 살짝 움직이는 원래 장면 그대로'
    if u.get('bite'):
        return '시식 장면 · 먹는 순간과 표정 반응(얼굴 화면 그대로)'
    if u['kind'] == 'visual' and u.get('overlaid'):
        return f'{ROLE_LABEL.get(u["role"], u["role"])} 장면 · 맛 평가 소리 위에 화면으로 사용'
    if u['kind'] == 'visual':
        return f'말 없는 {ROLE_LABEL.get(u["role"], u["role"])} 장면 · 음성이 없어도 보존'
    return '분석 결과가 없어 원본 유지'


def _pick_hook(units):
    """단독으로 의미가 유지되는 질문·평가 문장만 후킹으로 올린다(원래 맥락 보호)."""
    best = None
    for u in units[1:]:
        if u['kind'] != 'speech' or u.get('after_bite') or u['confidence'] < .7 or u['review'] or not u['complete']:
            continue
        if not ({'question', 'taste', 'con', 'pro'} & set(u['labels'])):
            continue
        if set(u['labels']) & {'repurchase'} or u['negated'] and 'taste' in u['labels']:
            continue  # 부정 평가는 앞뒤 맥락 없이 앞으로 옮기지 않음
        if re.match(r'^\s*(그래서|근데|그런데|그리고|그러니까|하지만|그래도|그리고)', u['text']) or re.search(r'(이거|그거|이건|그건|얘|걔|이게)\b', u['text']):
            continue  # 지시어·접속어: 순서를 바꾸면 의미가 달라질 수 있음
        length = u['speech_end'] - u['speech_start']
        if not 1.5 <= length <= 9:
            continue
        score = (2 if 'question' in u['labels'] else 1) + u['confidence']
        if not best or score > best[0]:
            best = (score, u)
    return best[1] if best else None



CONTI_MATCH = .7   # 문장 글자 중 이 비율 이상이 콘티 한 줄과 같은 순서로 겹치면 그 콘티 대사를 실제로 말한 것
CONTI_SHORTEST = 8  # 이보다 짧은 말('신당 어드벤.' 같은 끊긴 시도)은 우연히 겹칠 수 있어 콘티 대사로 보지 않는다


def conti_line_index(text, lines):
    """실제로 말한 문장이 영상 콘티의 어느 대사 줄인지(0부터) → 없으면 None.

    콘티는 '12칸'·'뜯어보겠습니다'로, 말은 '열두 칸'·'열어보겠습니다'로 조금 다르게 하기도 한다.
    그래서 완전히 같지 않아도 된다: 문장 글자의 70% 이상이 한 줄과 같은 순서로 겹치면 그 줄로 본다.
    """
    body = norm(text)
    if len(body) < CONTI_SHORTEST or not lines:
        return None
    best = None
    for i, line in enumerate(lines):
        target = norm(line)
        same = sum(m.size for m in difflib.SequenceMatcher(None, body, target, autojunk=False).get_matching_blocks())
        have = same / len(body)
        if have >= CONTI_MATCH and (best is None or have > best[0]):
            best = (have, i)
    return best[1] if best else None


INTERJECTION = re.compile(r'^(음+|어+|으+|아+|그+|저+|엄+|흠+|오+|와+|우와|헐)[.,…~?!]*$')

FRAGMENT_GAP = 1.   # 낱말 하나짜리 미완성 조각 뒤로 이만큼 말이 없으면 이어지는 말이 없는 조각('칸을'·'먼저'·'저')


def stray_fragments(units):
    """앞뒤 말과 이어지지 않는 군말·낱말 조각 → {id(unit): (사유 코드, 사유)}.

    퐁신당 1206 자동 편집: '음,'·'아,'가 문장 뒤에 붙어 남고, '칸을'·'먼저'처럼 다음 말이 몇 초 뒤에야 나오는
    낱말 하나가 따로 컷으로 남아 말이 중간에 끊긴 것처럼 들렸다(사용자: '말이 끊긴 부분').
    결론·점수·맛 평가 낱말("굿", "맛있다")은 조각으로 보지 않는다.
    """
    out = {}
    speech = sorted((u for u in units if u['kind'] == 'speech' and not u.get('drop')), key=lambda u: (u['asset_id'], u['start']))
    for i, u in enumerate(speech):
        text = u['text'].strip()
        if INTERJECTION.match(text) or not norm(text):
            out[id(u)] = ('filler', '군말·감탄사만 있는 조각(음·아·어·오?)')
            continue
        if len(text.split()) > 1 or u['complete'] or len(norm(text)) > 4 or set(u['labels']) & (MUST_KEEP | {'taste', 'pro', 'con', 'price'}):
            continue
        nxt = speech[i + 1] if i + 1 < len(speech) and speech[i + 1]['asset_id'] == u['asset_id'] else None
        end = u.get('speech_end', u['end'])
        if nxt is None or nxt.get('speech_start', nxt['start']) - end > FRAGMENT_GAP:
            out[id(u)] = ('fragment', '이어지는 말이 없는 낱말 조각(말이 끊긴 것처럼 들림)')
    return out

OVERLAY_ROLES = ('eating', 'crosssection', 'cutting', 'opening')


MONTAGE_FAST = ('packaging', 'opening')
MONTAGE_MAIN = ('eating', 'crosssection', 'cutting')


def hook_montage(hook, shots, fps=30, fast_piece=.28, max_fast=5):
    """후킹 발화 위에 제품 장면을 빠르게 얹는다(소리는 후킹 발화 그대로).

    완성본 1116 실측: 첫 3.5초 동안 제품을 하나씩 놓는 0.2초 컷 5개(1.4배속 기준, 원래 속도 약 0.28초)
    → 포장 클로즈업 → 한입 → 단면이 후킹 멘트 아래로 지나갔다. 같은 단면 컷은 본편에서 다시 쓰였다.
    반환: [(소리 기준 시작, 끝, 화면 시작, 역할)] — 후킹 발화 구간 안의 상대 시간이 아니라 원본 시간.
    """
    length = hook['end'] - hook['start']
    if length < 1.2:
        return []
    def spread(cands, n, gap):
        picked = []
        for sh in sorted(cands, key=lambda s: -(s['end'] - s['start'])):
            if all(abs(sh['start'] - p['start']) >= gap for p in picked):
                picked.append(sh)
            if len(picked) == n:
                break
        return sorted(picked, key=lambda s: s['start'])
    fast = spread([s for s in shots if s['role'] in MONTAGE_FAST and s['end'] - s['start'] >= fast_piece], max_fast, 5.)
    main = spread([s for s in shots if s['role'] in MONTAGE_MAIN and s['end'] - s['start'] >= .6], 2, 10.)
    step = 1 / fps
    snap = lambda x: round(x / step) * step
    pieces, t = [], snap(hook['start'])
    budget_fast = length - (.8 * len(main))
    for sh in fast:
        if t + fast_piece > hook['start'] + budget_fast:
            break
        mid = (sh['start'] + sh['end'] - fast_piece) / 2
        end = snap(t + fast_piece)
        pieces.append((t, end, mid, sh['role']))
        t = end
    if main:
        each = (hook['end'] - t) / len(main)
        if each >= .5:
            for k, sh in enumerate(main):
                end = snap(hook['end']) if k == len(main) - 1 else snap(t + each)
                take = min(end - t, sh['end'] - sh['start'])
                end = snap(t + take) if k < len(main) - 1 else end
                pieces.append((t, end, max(sh['start'], (sh['start'] + sh['end'] - (end - t)) / 2), sh['role']))
                t = end
    return pieces if len(pieces) >= 2 else []


DETAIL_TAKE = (8, .03)   # 단어 8개 미만·말소리 3% 미만인 영상 = 따로 찍은 디테일 컷(제품·포장·단면)
DETAIL_SHOW = (.8, 1.4)  # 디테일 컷 하나를 보여 주는 길이(완성본 1123 실측 0.75~1.5초)
DETAIL_LABELS = {'describe', 'intro', 'compare', 'taste', 'pro', 'con', 'price'}
# 말할 때는 얼굴 규칙(face_talk)에서도 따로 찍어 둔 제품·단면 컷은 '제품 설명'(포장·재료·필링 설명) 위에는 끼운다.
# 사용자(2026-11-23 '내가 중간중간 끼워둔 영상이 아예 없어'): 직접 편집본 1123도 필링·캐러멜칩·배시럽 설명 위에 같은 제품 컷을 넣었다.
# 맛 평가·장점·점수·총평은 얼굴(맛 평가는 먹는 화면 나레이션)로 둔다.
DESCRIBE_LABELS = {'describe', 'intro'}
FACE_LABELS = {'score', 'conclusion', 'repurchase', 'question', 'wrapup'}


def _product_blocks(kept):
    """발화 순서대로 제품 구간을 나눈다: 'N점 드릴게요'(점수)가 나오면 다음 제품."""
    blocks, k = [], 0
    for u in sorted((u for u in kept if u['kind'] == 'speech'), key=lambda u: (u['asset_id'], u['start'])):
        blocks.append((u, k))
        if 'score' in u['labels']:
            k += 1
    return blocks


NAME_STOP = {'먼저', '마지막', '마지막은', '다음', '다음은', '이건', '이거', '오늘', '오늘은', '편의점', '초콜릿', '다크', '밀크', '가나', '프리미엄',
             '제품', '그리고', '이렇게', '진짜', '완전', '이마트', '세븐일레븐', '씨유', '지에스', '모양', '똑같아요', '겉은', '안에는', '속에는', '들어갔습니다', '들어갔다는데', '들어있고', '들어가서'}
JOSA = ('부터는', '부터', '인데', '에는', '이라', '이에요', '예요', '은', '는', '이', '가', '도', '의', '에', '를', '을')


def _name_tokens(text):
    out = []
    # '허니&페어', '허니-페어'처럼 기호로 이은 이름은 한 단어로 본다(1122: '허니'·'페어인데'로 갈라져 '필링이랑'이 이름이 됐다).
    for raw in re.findall(r'[가-힣A-Za-z0-9]+(?:[&+·\-][가-힣A-Za-z0-9]+)*', text):
        word = re.sub(r'[^가-힣]', '', raw)
        for j in JOSA:
            if word.endswith(j) and len(word) - len(j) >= 2:
                word = word[:-len(j)]
                break
        if len(word) >= 2 and word not in NAME_STOP:
            out.append(word)
    return out


def _bigrams(text):
    t = re.sub(r'[^가-힣]', '', text)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def auto_products(kept):
    """등록한 제품이 없을 때: 제품마다(점수로 나눈 구간) 소개·설명 말에서 이름 후보를 뽑는다 → {구간: (이름, 그 구간만의 글자쌍)}.

    1122 가나 프리미엄 프로젝트는 제품 등록이 없어 디테일 컷 제품 근거가 하나도 없었다. 사용자 편집본 1123을 원본과 맞춰 보니
    디테일 컷은 정확히 말하는 제품 것만 썼다(소금우유 설명 위 = 소금우유 상자). 포장 글자 인식(OCR)은 저화질에서도
    '호지지'(호지차), '허니어'(허니페어)처럼 일부를 읽으므로, 말한 이름과 겹치는 글자쌍으로 제품을 붙인다.
    """
    tokens, firsts, scored = {}, {}, set()
    for u, k in _product_blocks(kept):
        if 'score' in u['labels']:
            scored.add(k)
        if set(u['labels']) & INTRO_LABELS:
            words = _name_tokens(u['text'])
            tokens.setdefault(k, []).extend(words)
            if len(firsts.setdefault(k, [])) < 4:
                firsts[k].extend(words)
    tokens = {k: v for k, v in tokens.items() if k in scored}   # 마지막 점수 뒤 총평은 제품 구간이 아님
    grams = {k: set().union(*(_bigrams(t) for t in v)) for k, v in tokens.items() if v}
    result = {}
    for k in grams:
        others = set().union(*(g for j, g in grams.items() if j != k)) if len(grams) > 1 else set()
        unique = grams[k] - others
        pool = firsts.get(k) or tokens[k]
        name = next((t for t in pool if len(_bigrams(t) & unique) >= 2), None) or max(pool, key=lambda t: (len(_bigrams(t) & unique), len(t)))
        mark = _bigrams(name) & unique
        if mark:
            result[k] = (name, mark)
    return result


MULTI = '__여러 제품__'


def _frame_product(row, evidence, asset_id, names):
    found = product_for([row], evidence or {}, asset_id)
    if found:
        return found['name']
    if not names:
        return None
    text = ''.join(o.get('text', '') for o in row.get('ocr') or [])
    got = _bigrams(text)
    hits = sorted(((len(got & g), name) for name, g in names.values()), reverse=True)
    if len(hits) > 1 and hits[1][0] >= 1:
        return MULTI   # 상자 여러 개가 함께 보임(제품 모아 보여 주기) → 한 제품 설명에는 쓰지 않고 첫 장면 후보
    if hits and hits[0][0] >= 1:
        return hits[0][1]
    return None


def _detail_shots(assets, frames_by_asset, evidence, names=None):
    """말소리가 거의 없는 '디테일 컷' 영상을 0.8~1.2초 장면으로 나누고, 제품 근거(등록 제품 또는 말한 이름과 포장 글자)를 붙인다.

    완성본 1123(가나 프리미엄 4종) 역추출: 화면 시간의 약 35%가 따로 찍은 디테일 컷(포장·개봉·단면, 0.75~1.5초)이었고
    첫 10초는 제품 4종을 들어 보이는 컷, 그 뒤로는 제품 소개·설명 발화 위에 같은 제품 컷이 얹혀 있었다.
    디테일 영상은 한 번에 이어 찍어 장면 전환이 없으므로(원본 260초 = 장면 1개) 장면 단위가 아니라 시간 단위로 나눈다.
    제품을 한 상자씩 이어서 찍으므로, 같은 제품 근거 사이(25초 이내) 구간도 그 제품으로 본다.
    """
    speaking = [a for a in assets if a['metadata'].get('has_video', True) and len(a['analysis'].get('words', [])) >= DETAIL_TAKE[0]]
    details = [a for a in assets if a['metadata'].get('has_video', True) and a not in speaking
               and sum(b - a0 for a0, b in a['analysis'].get('speech') or []) < DETAIL_TAKE[1] * a['metadata'].get('duration', 1)]
    if not details or not speaking:
        return []
    shots = []
    for a in details:
        rows = sorted(frames_by_asset.get(a['id'], []), key=lambda r: r['start'])
        labels = [_frame_product(r, evidence, a['id'], names) for r in rows]
        multi = [r['start'] for r, p in zip(rows, labels) if p == MULTI]
        labels = [MULTI if p and p != MULTI and any(abs(r['start'] - t) <= 1.5 for t in multi) else p for r, p in zip(rows, labels)]
        for i, p in enumerate(list(labels)):
            if p and p != MULTI:   # 근거 한 장면 앞뒤 3초(같은 장면)는 같은 상자
                for m in range(len(rows)):
                    if not labels[m] and rows[m]['shot'] == rows[i]['shot'] and abs(rows[m]['start'] - rows[i]['start']) <= 3:
                        labels[m] = p
        known = [(i, p) for i, p in enumerate(labels) if p and p != MULTI]
        for (i, p), (j, q) in zip(known, known[1:]):
            if p == q and rows[j]['start'] - rows[i]['start'] <= 25:
                for m in range(i + 1, j):
                    labels[m] = labels[m] or p
        # 상자를 연 뒤 낱개를 펼친 장면엔 글자가 거의 없다(1123: 크림브륄레 160초 앞면 → 166초 연 상자 → 188초 낱개).
        # 그래서 한 제품의 마지막 근거 뒤, 다음 제품 근거 3초 전까지(최대 40초) 글자가 거의 없는 장면은 같은 제품으로 본다.
        known = [(i, p) for i, p in enumerate(labels) if p]
        for n, (i, p) in enumerate(known):
            if p == MULTI:
                continue
            stop = rows[known[n + 1][0]]['start'] - 3 if n + 1 < len(known) else float('inf')
            for m in range(i + 1, len(rows)):
                if labels[m] or rows[m]['start'] > min(stop, rows[i]['start'] + 40) or rows[m]['shot'] != rows[i]['shot']:
                    break
                if len(rows[m].get('ocr') or []) <= 2:   # 글자가 여럿 보이면 상자 여러 개일 수 있어 비워 둔다
                    labels[m] = p
        i = 0
        while i < len(rows):
            j = i
            while j + 1 < len(rows) and labels[j + 1] == labels[i] and rows[j + 1]['shot'] == rows[i]['shot'] \
                    and rows[j + 1]['start'] - rows[i]['start'] < DETAIL_SHOW[1]:
                j += 1
            start, end = rows[i]['start'], rows[j]['end']
            if end - start >= DETAIL_SHOW[0] and labels[i] != MULTI:
                tags = {}
                for r in rows[i:j + 1]:
                    for tag, v in (r.get('tags') or {}).items():
                        tags[tag] = max(tags.get(tag, 0), v)
                role = next((r for r in ['crosssection', 'opening', 'packaging', 'cutting'] if r in tags or (r == 'crosssection' and 'cream' in tags)), 'packaging')
                moving = [r['motion'] for r in rows[i:j + 1] if r.get('motion') is not None]
                vecs = [r['vec'] for r in rows[i:j + 1] if r.get('vec') is not None]
                shots.append({'asset_id': a['id'], 'start': start, 'end': end, 'role': role, 'lineup': False,
                              'product': labels[i], 'used': False, 'motion': sum(moving) / len(moving) if moving else None,
                              'vec': _unit_vec(sum(vecs)) if vecs else None})
            i = j + 1
        # 여러 제품을 한꺼번에 들어 보이는 순간(CLIP '비교' 태그) → 첫 장면 후보. 3초 안에 이어지면 한 장면.
        moments = []
        for r, label in zip(rows, labels):
            if 'comparison' in (r.get('tags') or {}) or label == MULTI:
                if moments and r['start'] - moments[-1][1] <= 3:
                    moments[-1][1] = r['end']
                else:
                    moments.append([r['start'], r['end']])
        motion = lambda m0, m1: ([r['motion'] for r in rows if m0 <= r['start'] <= m1 and r.get('motion') is not None] or [None])
        shots += [{'asset_id': a['id'], 'start': m0 - .5, 'end': m1 + .5, 'role': 'packaging', 'lineup': True,
                   'product': None, 'used': False, 'motion': min(motion(m0, m1), key=lambda x: (x is None, x))} for m0, m1 in moments]
    return sorted(shots, key=lambda s: (s['asset_id'], s['start']))


LOOK_GAP = 6.       # 같은 제품 디테일 컷끼리 최소 간격(초). 같은 상자를 같은 자세로 든 장면이 두 번 나오지 않게
LINEUP_GAP = 15.    # 제품 여러 개를 함께 든 컷끼리 최소 간격(초)
REPEAT_NEAR = 4.    # 이미 화면에 나온 원본 구간에서 이만큼 안쪽이면 같은 장면으로 본다
MAX_LOOKS = 3       # 제품 하나에 디테일 컷 최대 3개(1123: 앞면 → 연 상자 → 펼친 낱개). 더 쓰면 비슷한 장면이 반복된다


LOOK_SIM = .88      # 장면 그림 특징 유사도가 이 이상이면 같은 장면(1123 직접 편집본이 한 제품에 쓴 컷끼리는 최대 .85)


def _unit_vec(v):
    import numpy as np
    v = np.asarray(v, dtype=np.float32)
    n = float(np.linalg.norm(v))
    return v / n if n else v


def _apart(a, b, gap):
    if a.get('vec') is not None and b.get('vec') is not None and float(a['vec'] @ b['vec']) >= LOOK_SIM:
        return False   # 시간은 떨어져도 그림이 같은 장면(예: 펼친 낱개를 두 번)
    return a['asset_id'] != b['asset_id'] or a['start'] - b['end'] >= gap or b['start'] - a['end'] >= gap


def _spread(pool, k, gap):
    """후보 컷 k개를 촬영 순서 전체에 고르게 고른다(서로 gap초 이상 떨어지게).

    사용자 직접 편집본 1123(원본 011213과 대조): 제품마다 디테일 영상 구간 처음·가운데·끝에서 한 컷씩
    (소금우유 69~104초 구간 → 68.6·76.6·96.8초, 호지차 0~62초 → 16.6·28·51.8초) 앞면 → 연 상자 → 펼친 낱개 순으로 썼다.
    이전 자동 편집은 구간 앞쪽 컷만 연달아 골라 같은 상자 앞면이 2~3번 나왔다(사용자: '똑같은 장면이 2번 나와').
    """
    pool = sorted(pool, key=lambda s: (s['asset_id'], s['start']))
    picked = []
    for j in range(min(k, len(pool))):
        # 구간을 k등분해 각 칸에서 가장 덜 흔들린 장면(움직임 값이 없으면 칸 가운데)을 고른다
        lo, hi = j * len(pool) / k, (j + 1) * len(pool) / k
        want = (lo + hi) / 2
        def rank(i):
            inside = lo <= i + .5 <= hi
            m = pool[i].get('motion')
            return (not inside, round(m / .03) if inside and m is not None else 0, abs(i + .5 - want))
        for i in sorted(range(len(pool)), key=rank):
            if pool[i] not in picked and all(_apart(pool[i], q, gap) for q in picked):
                picked.append(pool[i])
                break
    return sorted(picked, key=lambda s: (s['asset_id'], s['start']))


def _spoken(u, after=None):
    """쉼을 뺀 실제 말 길이(after가 있으면 그 시각 뒤만)."""
    a = u['start'] if after is None else after
    return u['end'] - a - sum(c1 - c0 for c0, c1 in u.get('pauses', []) if a < c0 < c1 < u['end'])


def _detail_wants(kept, allow=DETAIL_LABELS):
    """디테일 컷을 얹을 발화를 제품별로 모은다(소개·설명·맛 평가 앞부분). 점수·결론·시식 직후 반응은 얼굴."""
    wants, seen = {}, set()
    for u, k in _product_blocks(kept):
        name = (u.get('product') or {}).get('name') or u.get('auto_product')
        labels = set(u['labels'])
        if not name or u.get('overlay') or u.get('after_bite') or u.get('montage') or labels & FACE_LABELS or not labels & allow:
            continue
        if allow is DESCRIBE_LABELS:
            # 직접 편집본 1123: 제품 이름을 말하는 첫 설명('먼저 CU 소금우유는')은 상자를 든 얼굴 그대로,
            # 그다음 설명('밀크초콜릿에 … 필링이랑 캐러멜칩이 들어갔다는데')은 문장 전체를 같은 제품 컷으로 이어 덮는다.
            if name not in seen:
                seen.add(name)
                inner = [c for c in u.get('pauses', []) if u['start'] < c[0] < c[1] < u['end']]
                if not inner or _spoken(u, after=inner[0][1]) < DETAIL_SHOW[0]:
                    continue
                u['intro_face'] = inner[0][0]   # 'GS호지차부터는'(얼굴) / '겉이 다크 초콜릿인데'(상자 컷)
            if _spoken(u) < DETAIL_SHOW[0]:
                continue
            wants.setdefault(name, []).append(u)
            continue
        if u['end'] - u['start'] - .8 < DETAIL_SHOW[0]:
            continue
        wants.setdefault(name, []).append(u)
    return wants


def _storyboard(shots, names, wants, reserve=0):
    """제품마다 쓸 디테일 컷을 미리 정한다: 필요한 수(+첫 장면 자리)만큼 그 제품 촬영 구간 전체에 고르게."""
    story = {}
    for n in names:
        # 쉼으로 나뉜 긴 설명은 컷 두 개를 이어 쓴다(_overlay_details).
        k = min(MAX_LOOKS, sum(2 if _spoken(u) > 2.4 and u.get('pauses') else 1 for u in wants.get(n, [])) + reserve)
        by = {}
        for s in shots:
            if not s['lineup'] and s['product'] == n:
                by.setdefault(s['asset_id'], []).append(s)
        picked = []
        # 그 제품을 가장 오래 찍은 디테일 영상에서 먼저 고른다(1123: 제품별 컷은 전부 상자 하나씩 찍은 011213에서).
        for pool in sorted(by.values(), key=len, reverse=True):
            picked += _spread(pool, k - len(picked), LOOK_GAP)
        story[n] = picked
    return story


def _overlay_details(kept, shots, story=None, allow=DETAIL_LABELS):
    """제품 소개·설명·맛 평가 발화 앞부분에 같은 제품 디테일 컷 하나(0.8~1.4초)를 얹는다. 한 컷은 한 번만 쓴다."""
    wants = _detail_wants(kept, allow)
    story = story if story is not None else _storyboard(shots, list(wants), wants)
    count = 0
    for name, units in wants.items():
        for u in units:
            looks = [s for s in story.get(name, []) if not s['used']]
            if not looks:
                break
            s = looks[0]
            if allow is DESCRIBE_LABELS:
                # 문장 전체를 덮는다(중간에 얼굴로 잠깐 돌아왔다가 다시 컷으로 가는 깜빡임이 없게).
                # 긴 설명(쉼으로 나뉜 2.4초 이상)은 쉼에서 다음 컷으로 넘긴다(1123: 상자 여는 컷 → 낱개 컷).
                need = _spoken(u, u.get('intro_face') and next(c1 for c0, c1 in u['pauses'] if c0 == u['intro_face']))
                second = looks[1] if len(looks) > 1 and need > 2.4 and len(u.get('pauses', [])) > (1 if u.get('intro_face') else 0) else None
                first = _detail_window(s, shots, need if not second else need / 2)
                if not first:
                    continue
                u['overlay'] = {**first, 'role': s['role'], 'asset_id': s['asset_id']}
                if u.get('intro_face'):
                    u['overlay']['skip'] = 1
                s['used'] = True
                count += 1
                if second:
                    then = _detail_window(second, shots, need)
                    if then:
                        u['overlay']['then'] = {**then, 'role': second['role'], 'asset_id': second['asset_id']}
                        second['used'] = True
                        count += 1
                continue
            else:
                take = min(DETAIL_SHOW[1], s['end'] - s['start'], u['end'] - u['start'] - .8)
                if take < DETAIL_SHOW[0]:
                    continue
                mid = (s['start'] + s['end'] - take) / 2
            u['overlay'] = {'start': mid, 'end': mid + take, 'role': s['role'], 'asset_id': s['asset_id']}
            s['used'] = True
            count += 1
    return count


def _detail_window(s, shots, need):
    """디테일 컷 s를 need초까지 늘린 화면 구간. 같은 영상에서 같은 제품으로 이어지는 구간 안에서만 늘린다(다른 제품이 섞이지 않게)."""
    lo, hi = s['start'], s['end']
    run = sorted((x for x in shots if x['asset_id'] == s['asset_id'] and x['product'] == s['product']), key=lambda x: x['start'])
    for x in run:
        if x['start'] <= hi + .6 and x['end'] > hi:
            hi = x['end']
    for x in reversed(run):
        if x['end'] >= lo - .6 and x['start'] < lo:
            lo = x['start']
    take = min(need, hi - lo)
    if take < DETAIL_SHOW[0]:
        return None
    a = min(max(lo, (s['start'] + s['end'] - take) / 2), hi - take)
    return {'start': a, 'end': a + take}


def _opening_slot(shots, order, fps=30, length=11., piece=.9, story=None):
    """후 나레이션 자리: 첫 약 10초(원본 기준 11초 = 1.3배속 후 약 8.5초)를 사용자 편집본 1123 첫 부분처럼 채운다.

    1123 첫 10초 실측: 제품 4개를 들고 있는 컷 → 제품별 상자 컷(테이블) → 단면 컷 → 다시 들고 있는 컷, 한 컷 0.3~1초(배속 후).
    소리는 각 컷 원본 소리(말 없음). 캡컷에서 후킹 나레이션을 녹음해 얹는다. 말하는 원본은 쓰지 않는다(첫 문장이 바로 나오지 않게).
    같은 장면은 두 번 쓰지 않는다: 여러 제품 컷은 촬영 시간 전체에서 15초 이상 떨어진 것, 단면 컷은 영상 하나에 하나,
    제품 상자 컷은 그 제품 디테일 컷 계획(story)의 첫 컷(뒤에 나오는 설명 컷과 다른 장면).
    """
    step = 1 / fps
    snap = lambda x: round(x / step) * step
    lineup = _spread([s for s in shots if s['lineup'] and not s['used']], 6 if length > 11 else 4, LINEUP_GAP)
    if story is None:
        story = _storyboard(shots, order, {}, 1)
    boxes = {n: v[0] for n, v in story.items() if v and not v[0]['used']}
    cuts, seen = [], set()
    for s in sorted((s for s in shots if not s['used'] and not s['lineup'] and s['role'] == 'crosssection'), key=lambda s: (s['asset_id'], s['start'])):
        if s['asset_id'] not in seen and not any(s is v for vs in story.values() for v in vs):
            same = [c for c in shots if c['asset_id'] == s['asset_id'] and c['role'] == 'crosssection' and not c['lineup'] and not c['used']]
            mid = len(same) // 2   # 움직임 값이 없으면 단면 영상 가운데(자르는 손이 지나간 뒤 단면이 보이는 쪽)
            cuts.append(min(same, key=lambda c: (c.get('motion') is None, c.get('motion') or 0, abs(same.index(c) - mid))))   # 가장 덜 흔들린 단면 컷
            seen.add(s['asset_id'])
    picked = lineup[:2] + [boxes[n] for n in order if n in boxes] + cuts[:2] + lineup[2:]
    # 콘티 나레이션이 길면(1122 콘티 첫 세 줄 ≈ 10초) 컷을 늘리고, 그래도 모자라면 한 컷을 1.5초까지 길게 쓴다.
    piece = min(1.5, max(piece, length / max(1, len(picked))))
    units, total = [], 0.
    for s in picked:
        take = min(piece, s['end'] - s['start'], length - total)
        if take < .5:
            continue
        a = snap((s['start'] + s['end'] - take) / 2)
        units.append({'kind': 'visual', 'asset_id': s['asset_id'], 'filename': '', 'start': a, 'end': snap(a + take),
                      'role': s['role'], 'labels': [s['role']], 'visual_roles': [s['role']], 'text': '', 'review': ['후 나레이션 자리 · 캡컷에서 녹음'],
                      'drop': None, 'opening_slot': True})
        s['used'] = True
        total += take
        if total >= length - .5:
            break
    if units and total < length - .5:
        # 아직 나레이션보다 짧으면 앞에 쓴 컷과 다른 장면(6초 이상·그림 다름)의 단면·제품 모아 보여 주기 컷을 더 잇는다.
        chosen = [s for s in picked if s['used']]
        reserved = [v for vs in story.values() for v in vs]
        pool = [s for s in shots if not s['used'] and (s['lineup'] or s['role'] == 'crosssection')
                and not any(s is v for v in reserved) and all(_apart(s, c, LOOK_GAP) for c in chosen)]
        for s in _spread(pool, int((length - total) / piece) + 1, LOOK_GAP):
            take = min(piece, s['end'] - s['start'], length - total)
            if take < .5 or not all(_apart(s, c, LOOK_GAP) for c in chosen):
                continue
            a = snap((s['start'] + s['end'] - take) / 2)
            units.insert(len(units) - min(2, len(units) // 3), {   # 마지막 '다시 들고 있는 컷' 앞에 넣는다
                'kind': 'visual', 'asset_id': s['asset_id'], 'filename': '', 'start': a, 'end': snap(a + take),
                'role': s['role'], 'labels': [s['role']], 'visual_roles': [s['role']], 'text': '', 'review': ['후 나레이션 자리 · 캡컷에서 녹음'],
                'drop': None, 'opening_slot': True})
            s['used'] = True
            chosen.append(s)
            total += take
            if total >= length - .5:
                break
    return units if len(units) >= 3 else []


def _drop_repeats(kept):
    """같은 원본 장면이 두 번 보이지 않게, 얹은 화면(시식·디테일·단면) 중 이미 보인 화면 구간 근처(4초)는 뺀다(얼굴 화면으로 둔다).

    예시 영상 피드백(2026-11-23 '똑같은 장면이 2번 나와'): 1028초 먹는 화면을 한 번 얹고, 뒤에서 1024초 먹는 화면을
    또 얹었다. 화면에 나오는 원본 구간을 모두 모아, 앞에서 이미 나온 장면과 4초 안쪽이면 다시 얹지 않는다.
    """
    # 얹은 화면과 겹치는 단독 화면 구간(디테일 영상이 따로 남은 것)은 뺀다: 얹은 쪽이 제품 설명과 맞춰져 있다.
    laid = [(u['overlay'].get('asset_id', u['asset_id']), u['overlay']['start'], u['overlay']['end']) for u in kept if u.get('overlay')]
    laid += [(u['asset_id'], u['start'], u['end']) for u in kept if u.get('opening_slot')]
    kept[:] = [u for u in kept if u['kind'] != 'visual' or u.get('opening_slot')
               or not any(a == u['asset_id'] and u['start'] < y and u['end'] > x for a, x, y in laid)]
    # 말하는 얼굴 화면(원래 화면)은 비교하지 않는다: 먹고 나서 바로 말하는 장면은 같은 카메라가 이어진 것이다.
    shown = [(u['asset_id'], u['start'], u['end']) for u in kept if u['kind'] == 'visual']
    for u in kept:
        for p in u.get('montage') or []:
            shown.append((p[4] if len(p) > 4 else u['asset_id'], p[2], p[2] + p[1] - p[0]))
    dropped = 0
    for u in kept:
        o = u.get('overlay')
        if not o or o.get('asset_id', u['asset_id']) == u['asset_id']:
            continue   # 말하는 원본의 먹는 화면은 빼지 않는다(사용자: '먹방 모습이 사라짐'. 직접 편집본도 1135초 먹는 화면을 두 번 썼다)
        aid = o['asset_id']
        if any(a == aid and o['start'] - y < REPEAT_NEAR and x - o['end'] < REPEAT_NEAR for a, x, y in shown):
            u.pop('overlay')
            dropped += 1
            continue
        shown.append((aid, o['start'], o['end']))
    return dropped


def _opening_lineup(hook, shots, fps=30, piece=(.8, 1.2)):
    """첫 멘트 아래 제품 포장·들어 보이기 컷을 0.8~1.2초씩 잇는다(얼굴은 첫 멘트 끝 0.6초에 돌아온다).

    완성본 1123: 첫 10초가 제품 4종을 들어 보이는 컷과 포장 컷(0.5~1.5초)이었고, 이전 자동 편집처럼 같은 단어를
    0.28초 조각으로 쪼개 화면만 바꾸는 방식은 없었다(사용자: '초반에 왜 그럼').
    """
    length = hook['end'] - hook['start'] - .6
    if length < 2 * piece[0]:
        return []
    # 첫 멘트는 보통 특정 제품 이야기라, 여러 제품을 함께 들어 보이는 컷만 쓴다(한 제품 포장 컷은 다른 제품을 말할 때 섞일 수 있음).
    picked = _spread([s for s in shots if not s['used'] and s['lineup']], 6, LINEUP_GAP)   # 같은 순간을 두 번 쓰지 않게
    step = 1 / fps
    snap = lambda x: round(x / step) * step
    pieces, t = [], snap(hook['start'])
    for s in picked:
        room = hook['start'] + length - t
        if room < piece[0]:
            break
        take = min(piece[1], s['end'] - s['start'], room)
        if take < piece[0]:
            continue
        end = snap(t + take)
        v0 = (s['start'] + s['end'] - (end - t)) / 2
        pieces.append((t, end, v0, s['role'], s['asset_id']))
        s['used'] = True
        t = end
    return pieces if len(pieces) >= 2 else []


def overlay_eating(kept, window=240., extra=(), eating_only=False):
    """맛 평가 발화 위에 가까운 '말 없는 시식·단면 컷'을 화면으로 얹는다(소리는 발화 그대로).

    완성본 1116을 원본과 대조한 결과: 소리 컷 60개 중 28개가 이 방식(먹는 화면 + 나중에 말한 평가 소리)이었고,
    그중 22개는 화면이 소리보다 앞선 장면(중앙값 105초 전, 최대 147초 전)이며 화면도 촬영 순서대로 이어졌다.
    완성본 화면은 원본을 좌우반전한 상태였다(자동 적용하지 않음).
    제품을 들어 보이며 소개하는 말, 점수("N점 드릴게요"), 결론은 얼굴이 보이는 원래 화면을 그대로 쓴다.
    얹는 데 쓴 시식 컷은 단독 구간으로는 넣지 않는다(같은 장면이 두 번 나오지 않게).
    """
    # eating_only(사용자 규칙 '먹을 때만 나레이션'): 먹는 화면만 얹고, 총평처럼 카메라 보고 하는 말에는 얹지 않는다.
    roles = ('eating',) if eating_only else OVERLAY_ROLES
    pool = [{'unit': u, 'cursor': u['start']} for u in kept if u['kind'] == 'visual' and u['role'] in roles and not u.get('bite')]
    # 말없는 먹는 구간에서 고른 먹방 순간(한입·단면 보여 주기). 시식 나레이션(첫 소감 위 한입 화면)과 겹치거나 이미 있는 화면은 빼고.
    taken = [(u['asset_id'], u['overlay']['start'], u['overlay']['end']) for u in kept if u.get('overlay')] + \
            [(u['asset_id'], u['start'], u['end']) for u in kept if u['kind'] == 'visual']
    pool += [{'unit': m, 'cursor': m['start']} for m in extra
             if not any(a == m['asset_id'] and m['start'] - y < 2 and x - m['end'] < 2 for a, x, y in taken)]
    used, count = set(), 0
    # 점수("N점 드릴게요")가 나오면 다음 제품이다. 점수를 건너뛴 화면은 다른 제품이라 쓰지 않는다
    # (예시 영상 피드백 '완전 딴 장면': 소금우유 소감 위에 점수 뒤 허니페어 개봉 화면이 얹혔다).
    scores = {}
    for u in kept:
        if u['kind'] == 'speech' and 'score' in u['labels']:
            scores.setdefault(u['asset_id'], []).append(u.get('speech_start', u['start']))
    intros = {}
    for u in kept:
        if u['kind'] == 'speech' and set(u['labels']) & INTRO_LABELS:
            intros.setdefault(u['asset_id'], []).append(u.get('speech_start', u['start']))
    def same_product(asset_id, a, b):
        lo, hi = min(a, b), max(a, b)
        if any(lo < t < hi for t in scores.get(asset_id, [])):
            return False
        if len(scores.get(asset_id, [])) < 2:
            return True
        # 여러 제품 영상: 점수와 다음 제품 소개 사이(다음 제품을 미리 뜯는 등)는 어느 제품인지 모른다.
        # 화면은 이 제품을 소개한 말 이후 것만 쓴다(1122 원본 359초: 호지차 소개 전 허니페어 개봉 화면).
        last = max([t for t in scores[asset_id] if t <= lo] + [-1.])
        first = min([t for t in intros.get(asset_id, []) if t > last] + [float('inf')])
        return lo >= first - 1
    wraps = 0
    for s in sorted((u for u in kept if u['kind'] == 'speech'), key=lambda u: (u['asset_id'], u['start'])):
        labels = set(s['labels'])
        # 전체 총평(마지막 점수 뒤)도 한 줄 걸러 먹는 화면을 얹는다(직접 편집본 1123: 총평 1158~1224초 말 위에 1188·1197·1210초 먹는 화면).
        # 총평은 네 제품 전체 이야기라 제품 경계를 따지지 않는다.
        wrap = 'wrapup' in labels and 'score' not in labels and not s.get('after_bite')
        if wrap and eating_only:
            continue
        if wrap:
            wraps += 1
            if wraps % 2 == 0:
                continue
        elif s.get('after_bite') or not labels & {'taste', 'pro', 'con'} or labels & {'score', 'conclusion', 'repurchase', 'intro', 'describe', 'compare'}:
            continue
        name = (s.get('product') or {}).get('name')
        best = None
        for p in pool:
            v = p['unit']
            if v['asset_id'] != s['asset_id'] or v['end'] - p['cursor'] < .6:
                continue
            other = (v.get('product') or {}).get('name')
            if not wrap and name and other and name != other:
                continue
            if not wrap and not same_product(s['asset_id'], p['cursor'], s['speech_start'] if 'speech_start' in s else s['start']):
                continue
            gap = s['start'] - v['end'] if v['end'] <= s['start'] else (v['start'] - s['end']) * 4 + 1   # 먹고 나서 말한 경우를 우선
            rank = (not v.get('eating_moment'), gap)   # 먹는 구간에서 고른 한입·단면 보여 주기 순간을 먼저(직접 편집본 방식)
            if 0 <= gap <= window and (best is None or rank < best[0]):
                best = (rank, p)
        if not best:
            continue
        p = best[1]
        take = min(p['unit']['end'] - p['cursor'], s['end'] - s['start'])
        s['overlay'] = {'start': p['cursor'], 'end': p['cursor'] + take, 'role': p['unit']['role']}
        p['cursor'] += take
        used.add(id(p['unit']))
        count += 1
    laid = [u for u in kept if id(u) in used]
    for u in laid:
        u['overlaid'] = True
    return [u for u in kept if id(u) not in used], count, laid


def _group_by_product(units):
    """확실한 제품(confirmed)만 기준으로 묶는다. 근거 약한 단위는 앞 단위의 그룹에 붙인다."""
    notes, groups, order = [], {}, []
    current = None
    for u in units:
        p = u.get('product')
        name = p['name'] if p and p['status'] == 'confirmed' else None
        if name:
            current = name
        key = current or '_none'
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(u)
        if p and p['status'] != 'confirmed' and name is None:
            u['review'].append(f'제품 "{p["name"]}"은 연속성 근거만 있어 확정하지 않았어요')
    if len([k for k in order if k != '_none']) > 1:
        notes.append('여러 제품 감지: 제품별로 묶어 정렬했어요. 서로 다른 제품의 장면이 섞이지 않았는지 확인하세요.')
    return [u for k in order for u in groups[k]], notes


def _cut_pauses(kept):
    """문장 안 쉼을 잘라 조각으로 나눈다. 화면을 얹은(시식 컷) 문장은 화면도 조각 길이만큼 이어서 나눈다."""
    out = []
    for u in kept:
        pieces, t = [], u['start']
        if not u.get('montage'):   # 후킹 몽타주는 소리 기준으로 화면이 짜여 있어 그대로 둔다
            for c0, c1 in u.get('pauses', []):
                if t < c0 < c1 < u['end']:
                    pieces.append((t, c0))
                    t = c1
        pieces.append((t, u['end']))
        if len(pieces) == 1:
            out.append(u)
            continue
        over, used = u.get('overlay'), 0.
        for k, (a, b) in enumerate(pieces):
            piece = {**u, 'start': a, 'end': b, 'pauses': [], 'piece': k}
            if over and k < over.get('skip', 0):
                piece['overlay'] = None   # 제품 이름을 말하는 앞부분은 얼굴
                out.append(piece)
                continue
            if over and over.get('then') and used >= 1.:
                over, used = over['then'], 0.   # 쉼에서 다음 컷으로
            if over:
                v0 = over['start'] + used
                piece['overlay'] = {**over, 'start': v0, 'end': min(over['end'], v0 + b - a)} if over['end'] - v0 >= .3 else None
                used += b - a
            out.append(piece)
    return out


def _merge_clips(kept, assets, rules, fps):
    """연속·근접 단위를 한 클립으로 합침(0.5초 미만 공백은 자연스러운 호흡으로 유지)."""
    meta = {a['id']: a for a in assets}
    clips, cur = [], None
    for u in kept:
        a = meta[u['asset_id']]
        frame = _frame_for(a, rules)
        if u.get('montage'):
            if cur:
                clips.append(cur)
            for a0, a1, v0, role, *vid in u['montage']:
                clips.append({'asset_id': u['asset_id'], 'start': a0, 'end': a1, 'frame': frame,
                              'visual_asset_id': vid[0] if vid else u['asset_id'], 'visual_start': v0, 'visual_end': v0 + (a1 - a0),
                              'guided': {'units': [{**_brief(u), 'reason': (_reason(u) + ' · 아래 화면은 ' if u.get('bed_laid') else '첫 장면 · 화면은 ') + ROLE_LABEL.get(role, role) + ' 컷'}]}})
            last = u['montage'][-1][1]
            cur = {'asset_id': u['asset_id'], 'start': last, 'end': u['end'], 'frame': frame,
                   'guided': {'units': [_brief(u)]}} if u['end'] - last >= 1 / fps else None
            continue
        over = u.get('overlay')
        if over:
            # 화면만 다른 장면(시식·단면)으로 바꾸는 구간은 따로 떼어 낸다. 시식 컷이 발화보다 짧으면 남는 뒷부분은 원래 화면.
            if cur:
                clips.append(cur)
            take = over['end'] - over['start']
            whole = (u['end'] - u['start']) - take < .4
            split = u['end'] if whole else u['start'] + take
            clips.append({'asset_id': u['asset_id'], 'start': u['start'], 'end': split, 'frame': frame,
                          'visual_asset_id': over.get('asset_id', u['asset_id']), 'visual_start': over['start'], 'visual_end': over['end'],
                          'guided': {'units': [{**_brief(u), 'reason': _reason(u) + (' · 먹는 화면 위 소감 나레이션' if over.get('narration') else f' · 화면은 {ROLE_LABEL.get(over["role"], over["role"])} 컷')}]}})
            cur = None if whole else {'asset_id': u['asset_id'], 'start': split, 'end': u['end'], 'frame': frame,
                                      'guided': {'units': [_brief(u)]}}
            continue
        # 문장 사이 0.3초 미만 공백은 이어 붙여 자연스럽게(말 위주 편집·같은 문장의 쉼 조각은 이어 붙이지 않는다).
        join = .04 if rules.get('tight') or rules.get('no_silence') or u.get('piece') else .3
        if cur and not cur.get('visual_asset_id') and cur['asset_id'] == u['asset_id'] and 0 <= u['start'] - cur['end'] < join:
            cur['end'] = max(cur['end'], u['end'])
            cur['guided']['units'].append(_brief(u))
        else:
            if cur:
                clips.append(cur)
            cur = {'asset_id': u['asset_id'], 'start': u['start'], 'end': u['end'],
                   'frame': frame, 'guided': {'units': [_brief(u)]}}
    if cur:
        clips.append(cur)
    out = []
    # 문장 사이를 0.01초로 맞추는 편집은 컷도 0.01초 단위로 둔다. 프레임(1/30초)에 맞춰 늘리면 컷마다 최대 0.06초씩 쉼이 되살아난다.
    # 화면은 렌더가 타임라인 누적 시각에 맞춰 프레임을 나누므로 소리와 어긋나지 않는다(worker.piece_frames).
    fps = 100 if 'sentence_gap' in rules else fps
    for i, c in enumerate(clips, 1):
        first = c['guided']['units'][0]
        prev = out[-1] if out else None
        c['id'] = f'guided-{i:03}'
        c['label'] = f'{i}. {first["role_label"]}' + (f' · {first["text"][:30]}' if first['text'] else '')
        c['start'] = max(0., math.floor(c['start'] * fps + 1e-6) / fps)
        c['end'] = max(c['start'] + 1 / fps, math.ceil(c['end'] * fps - 1e-6) / fps)
        c['end'] = min(c['end'], math.floor(meta[c['asset_id']]['metadata']['duration'] * fps) / fps)
        if prev and prev['asset_id'] == c['asset_id'] and prev['start'] < c['start'] < prev['end'] + 1e-6:
            # 프레임 맞춤(시작 내림·끝 올림) 때문에 바로 이어지는 두 클립이 1프레임 겹치면 같은 소리가 두 번 난다.
            shift = prev['end'] - c['start']
            c['start'] = prev['end']
            if c.get('visual_asset_id'):
                c['visual_start'] += shift
        if c.get('visual_asset_id'):
            limit = meta[c['visual_asset_id']]['metadata']['duration']
            c['visual_start'] = max(0., min(c['visual_start'], limit - 2 / fps))
            c['visual_end'] = min(limit, max(c['visual_start'] + 1 / fps, min(c['visual_end'], c['visual_start'] + c['end'] - c['start'])))
        if rules.get('event') and not any(x['text'] for x in c['guided']['units']):
            c['volume'], c['denoise'] = SCENE_AUDIO_VOLUME, True   # 말 없는 행사 장면: 현장음 -20dB + 노이즈 제거
        if c['end'] > c['start']:
            out.append(c)
    return out


def _brief(u):
    return {'role': u['role'], 'role_label': LABEL_KO.get(u['role']) or ROLE_LABEL.get(u['role'], u['role']),
            'text': u['text'], 'start': u['start'], 'end': u['end'], 'reason': _reason(u),
            'product': (u.get('product') or {}).get('name'),
            'review': u['review']}


def _frame_for(asset, rules):
    mode = rules['frame']
    w, h = asset['metadata'].get('width') or 0, asset['metadata'].get('height') or 0
    rotation = asset['metadata'].get('rotation', 0)
    if rotation in (90, -90, 270, -270):
        w, h = h, w
    if mode == 'auto':
        # 세로 원본은 확대하지 않고 그대로, 가로 원본은 제품을 자르지 않도록 흐린 배경
        mode = 'fit' if h >= w else 'blur'
    return {'mode': mode, 'x': .5, 'y': .5, 'zoom': 1, **({'flip': True} if rules.get('flip') else {})}


# ------------------------------------------------------- 영상 유형 추정/프로필
def detect_style(assets, frames_by_asset=None):
    """업로드 구성으로 5개 유형 중 추정. 사용자가 고른 값이 항상 우선."""
    frames_by_asset = frames_by_asset or {}
    videos = [a for a in assets if a['metadata'].get('has_video', True)]
    narration = [a for a in assets if not a['metadata'].get('has_video', True)]
    total = sum(a['metadata']['duration'] for a in videos) or 1
    spoken = sum(w['end'] - w['start'] for a in videos for w in a['analysis'].get('words', []))
    ratio = spoken / total
    rows = [r for a in videos for r in frames_by_asset.get(a['id'], [])]
    n = len(rows) or 1
    cooking = sum('cooking' in r.get('tags', {}) for r in rows) / n
    eating = sum('eating' in r.get('tags', {}) for r in rows) / n
    reasons = [f'영상 {len(videos)}개, 나레이션 파일 {len(narration)}개, 말하는 비율 {ratio:.0%}, 조리 장면 {cooking:.0%}, 먹는 장면 {eating:.0%}']
    if len(videos) <= 2 and not narration and ratio >= .3:
        return 'oneshot', .7, reasons
    if narration or ratio < .2 or len(videos) >= 4:
        if cooking >= .3:
            return ('recipe' if eating < .08 else 'cook_mukbang'), .5, reasons
        if eating >= .08:
            return 'restaurant', .4, reasons
        return 'vlog', .4, reasons
    return 'oneshot', .4, reasons


def learn_profile(state, assets):
    """사용자가 직접 다듬은 편집본에서 스타일 수치를 학습(프로젝트에 저장해 다음 편집에 사용)."""
    clips = state.get('clips', [])
    if len(clips) < 3:
        return None
    lengths = [c['end'] - c['start'] for c in clips]
    kept_pauses = []
    for a, b in zip(clips, clips[1:]):
        if a['asset_id'] == b['asset_id'] and b['start'] >= a['end']:
            kept_pauses.append(b['start'] - a['end'])
    lengths.sort()
    return {'clips': len(clips), 'avg_clip': round(sum(lengths) / len(lengths), 2), 'median_clip': round(lengths[len(lengths) // 2], 2),
            'total': round(sum(lengths), 2), 'avg_removed_gap': round(sum(kept_pauses) / len(kept_pauses), 2) if kept_pauses else None,
            'note': '직접 수정한 편집본 기준 통계입니다. 다음 자동 편집의 컷 길이 상한과 목표 길이에 참고합니다.'}


def apply_profile(rules, profile):
    """학습된 프로필로 목표 길이·컷 길이 상한을 조정(지침이 명시한 목표 길이는 유지)."""
    if not profile:
        return rules
    rules = dict(rules)
    if profile.get('median_clip') and rules['style'] != 'oneshot':
        rules['max_silent'] = max(2.0, min(8.0, profile['median_clip'] * 1.5))
        rules['applied'] = rules['applied'] + [f'내 편집 스타일 반영: 말 없는 컷 최대 {rules["max_silent"]:.1f}초']
    return rules


# ----------------------------------------------------------- 나레이션(후녹음) 연결
def narration_lines(asset, limit=60):
    """후녹음 나레이션 음성 → 문장 목록. 어떤 장면에 붙일지는 사용자가 확인한다."""
    duration = asset['metadata']['duration']
    sentences = [s for s in mark_redundant(split_sentences(asset['analysis'].get('words', []), duration, gap=.9)) if not s['drop']]
    return [{'index': i, 'asset_id': asset['id'], 'filename': asset['name'], 'start': round(max(0., s['start'] - .1), 3),
             'end': round(min(duration, s['end'] + .2), 3), 'text': s['text'], 'confidence': s['confidence'],
             'labels': [l for l in s['labels'] if l in LABEL_KO], 'status': 'pending', 'suggestions': [],
             'takes': s.get('takes', 1), 'quality_notes': s.get('quality_notes', [])}
            for i, s in enumerate(sentences[:limit])]


def link_narration(state, line, visual, assets, fps=30):
    """나레이션 한 문장을 사용자가 확인한 영상 구간에 연결한다.

    - 나레이션 음성이 원음을 대신하고, 영상은 선택 구간을 쓴다(visual_*).
    - 선택한 영상 구간과 겹치는 기존 촬영 원음 클립 부분은 대체한다.
    - 영상이 나레이션보다 짧으면 가능한 만큼 앞으로 연장하고, 그래도 짧으면 경고(마지막 프레임 유지).
    반환: (새 state, 경고 목록)
    """
    warnings = []
    narr_len = line['end'] - line['start']
    source = assets[visual['asset_id']]
    limit = source['metadata']['duration']
    v0 = max(0., min(float(visual['start']), limit - 1 / fps))
    v1 = min(limit, max(float(visual['end']), v0 + narr_len))
    if v1 - v0 < narr_len - 1 / fps:
        warnings.append('선택한 영상이 나레이션보다 짧아 마지막 프레임을 유지합니다. 다른 구간을 추가로 선택하는 것을 권장해요.')
    v1 = min(v1, v0 + narr_len)
    new = {'id': f'narr-{line["asset_id"][:6]}-{line["index"]}', 'asset_id': line['asset_id'], 'start': line['start'],
           'end': line['end'], 'visual_asset_id': visual['asset_id'], 'visual_start': v0, 'visual_end': max(v1, v0 + 1 / fps),
           'label': f'나레이션 {line["index"] + 1}. {line["text"][:30]}', 'frame': _frame_for(source, {'frame': 'auto'}),
           'guided': {'units': [{'role': 'narration', 'role_label': '나레이션', 'text': line['text'], 'start': line['start'],
                                  'end': line['end'], 'reason': '사용자가 확인한 장면에 나레이션 연결', 'product': None, 'review': []}]}}
    out, inserted = [], False
    clips = [c for c in state.get('clips', []) if c['id'] != new['id']]
    for clip in clips:
        if clip['asset_id'] == visual['asset_id'] and not clip.get('visual_asset_id') and clip['start'] < v1 and clip['end'] > v0:
            if not inserted:
                inserted = True
                out.append(('mark', None))
            for a, b in _subtract([clip['start'], clip['end']], [(v0, v1)]):
                if b - a >= 1 / fps:
                    out.append(('clip', {**clip, 'id': f'{clip["id"]}.{round(a * 1000)}', 'start': a, 'end': b}))
        else:
            out.append(('clip', clip))
    result = []
    for kind, value in out:
        result.append(new if kind == 'mark' else value)
    if not inserted:
        # 대체할 원음 클립이 없으면, 이미 연결된 나레이션 문장 순서에 맞춰 뒤에 붙임
        result.append(new)
    state = {**state, 'clips': result}
    return state, warnings

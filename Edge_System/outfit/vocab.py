"""F2. 옷 태그 고정 어휘.

LLM 이 이 목록 안에서만 고르게 해야
  - 정답(본인이 정리한 태그)과 1:1 로 비교해 정확도를 수치로 낼 수 있고
  - F3 유사 코디 판정(태그가 같은지)이 표기 차이(예: '데님' vs '청바지') 때문에 틀리지 않는다.
어휘를 추가할 때는 이 파일만 고치면 된다 (프롬프트·검증·정확도 평가가 모두 이 목록을 사용).
"""

TOP_TYPES = ['티셔츠', '긴팔티', '셔츠', '니트', '맨투맨', '후드티', '블라우스', '확인불가']
BOTTOM_TYPES = ['청바지', '슬랙스', '면바지', '치마', '반바지', '트레이닝바지', '확인불가']
OUTER_TYPES = ['없음', '코트', '패딩', '자켓', '가디건', '점퍼', '후드집업']
COLORS = ['검정', '흰색', '회색', '네이비', '파랑', '하늘색', '베이지', '갈색', '카키',
          '빨강', '분홍', '노랑', '초록', '보라', '기타']

UNKNOWN = '확인불가'

FIELDS = {
    'top_type': TOP_TYPES,
    'top_color': COLORS + [''],
    'bottom_type': BOTTOM_TYPES,
    'bottom_color': COLORS,
    'outer_type': OUTER_TYPES,
    'outer_color': COLORS + [''],
}


def validate(tags: dict):
    """LLM 응답을 검증·정리한다. 성공하면 (정리된 dict, None), 실패하면 (None, 오류 메시지)."""
    if not isinstance(tags, dict):
        return None, 'JSON 객체가 아님'
    out = {}
    for key, allowed in FIELDS.items():
        v = tags.get(key, '')
        v = '' if v is None else str(v).strip().lstrip('#')
        if key == 'outer_color' and out.get('outer_type') == '없음':
            v = ''
        if key == 'top_color' and out.get('top_type') == UNKNOWN:
            v = ''                       # 상의가 안 보이면 색도 없음 ('기타'로 와도 비움)
        if v not in allowed:
            return None, f'{key}={v!r} 는 허용 어휘가 아님'
        out[key] = v
    if out['top_type'] != UNKNOWN and not out['top_color']:
        return None, 'top_color 누락'
    if out['outer_type'] != '없음' and not out['outer_color']:
        return None, 'outer_color 누락'
    return out, None


def outfit_label(tags: dict):
    """사람이 읽는 요약. 예) '파랑 청바지 + 검정 점퍼'
    상의는 아우터 안에 입으므로, 아우터가 있어서 상의가 안 보이면('확인불가') 상의는 적지 않는다."""
    has_outer = tags.get('outer_type') not in ('', None, '없음')
    parts = []
    for kind in ('top', 'bottom'):
        t, c = tags.get(f'{kind}_type', ''), tags.get(f'{kind}_color', '')
        if t == UNKNOWN:
            if kind == 'top' and has_outer:
                continue
            c = ''
        parts.append(f'{c} {t}'.strip())
    if has_outer:
        parts.append(f"{tags.get('outer_color', '')} {tags['outer_type']}".strip())
    return ' + '.join(p for p in parts if p)

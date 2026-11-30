"""F2. Vision LLM 옷 태그 생성.

촬영된 세트(앞·뒤 2장)만 LLM 에 보내 상의·하의·아우터 종류와 색상을 JSON 으로 받는다.
  - 고정 어휘(vocab.py) 밖의 값이나 JSON 형식 오류 -> 최대 MAX_ATTEMPTS 번 재시도
  - 끝내 실패해도 예외를 던지지 않고 status='failed' 를 돌려줌 -> 사진은 그대로 게시

환경변수 (API 키는 코드·저장소에 넣지 않음)
  LLM_PROVIDER   gemini | openai | none   (기본: 키가 있는 쪽 자동 선택, 없으면 none)
  GEMINI_API_KEY / GEMINI_MODEL (기본 gemini-2.5-flash)
  OPENAI_API_KEY / OPENAI_MODEL (기본 gpt-4o-mini)
"""
import base64
import json
import os
import re
import time

import requests

from .vocab import BOTTOM_TYPES, COLORS, OUTER_TYPES, TOP_TYPES, validate

MAX_ATTEMPTS = 3
TIMEOUT = 40

PROMPT = f"""두 장의 사진은 같은 사람의 앞모습과 뒷모습입니다. 이 사람이 입은 옷을 아래 JSON 형식으로만 답하세요.
각 값은 반드시 주어진 목록 중 하나를 그대로 골라야 합니다. 다른 말은 쓰지 마세요.

- top_type (상의 종류): {', '.join(TOP_TYPES)}
- top_color (상의 색): {', '.join(COLORS)}
- bottom_type (하의 종류): {', '.join(BOTTOM_TYPES)}
- bottom_color (하의 색): {', '.join(COLORS)}
- outer_type (아우터): {', '.join(OUTER_TYPES)}
- outer_color (아우터 색, 아우터가 '없음'이면 빈 문자열): {', '.join(COLORS)}

규칙: 원피스는 top_type 을 '확인불가', bottom_type 을 '치마'로 적는다. 아우터에 가려 상의가 보이지 않으면 top_type, top_color 를 '확인불가', '기타'로 적는다.
예시: {{"top_type": "니트", "top_color": "베이지", "bottom_type": "청바지", "bottom_color": "파랑", "outer_type": "없음", "outer_color": ""}}"""


def _b64(path):
    with open(path, 'rb') as f:
        return base64.b64encode(f.read()).decode('ascii')


def _extract_json(text):
    text = text.strip()
    m = re.search(r'\{.*\}', text, re.S)   # ```json ... ``` 로 감싸 오는 경우 대비
    return json.loads(m.group(0) if m else text)


def provider_name():
    p = os.environ.get('LLM_PROVIDER', '').lower()
    if p:
        return p
    if os.environ.get('GEMINI_API_KEY'):
        return 'gemini'
    if os.environ.get('OPENAI_API_KEY'):
        return 'openai'
    return 'none'


def _call_gemini(images, extra=''):
    model = os.environ.get('GEMINI_MODEL', 'gemini-2.5-flash')
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
    parts = [{'text': PROMPT + extra}]
    for p in images:
        parts.append({'inline_data': {'mime_type': 'image/jpeg', 'data': _b64(p)}})
    body = {'contents': [{'parts': parts}],
            'generationConfig': {'temperature': 0, 'responseMimeType': 'application/json'}}
    res = requests.post(url, json=body, timeout=TIMEOUT,
                        headers={'x-goog-api-key': os.environ['GEMINI_API_KEY']})
    res.raise_for_status()
    data = res.json()
    return data['candidates'][0]['content']['parts'][0]['text'], model


def _call_openai(images, extra=''):
    model = os.environ.get('OPENAI_MODEL', 'gpt-4o-mini')
    content = [{'type': 'text', 'text': PROMPT + extra}]
    for p in images:
        content.append({'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + _b64(p), 'detail': 'low'}})
    body = {'model': model, 'temperature': 0, 'response_format': {'type': 'json_object'},
            'messages': [{'role': 'user', 'content': content}]}
    res = requests.post('https://api.openai.com/v1/chat/completions', json=body, timeout=TIMEOUT,
                        headers={'Authorization': 'Bearer ' + os.environ['OPENAI_API_KEY']})
    res.raise_for_status()
    return res.json()['choices'][0]['message']['content'], model


def tag_outfit(front_path, back_path):
    """반환: {'status': 'ok'|'failed', 'tags': dict|None, 'raw': {...기록용}}"""
    provider = provider_name()
    raw = {'provider': provider, 'attempts': []}
    if provider == 'none':
        raw['error'] = 'LLM API 키 없음 (GEMINI_API_KEY 또는 OPENAI_API_KEY 설정 필요)'
        return {'status': 'failed', 'tags': None, 'raw': raw}
    call = {'gemini': _call_gemini, 'openai': _call_openai}.get(provider)
    if call is None:
        raw['error'] = f'알 수 없는 LLM_PROVIDER={provider}'
        return {'status': 'failed', 'tags': None, 'raw': raw}

    extra = ''
    for attempt in range(1, MAX_ATTEMPTS + 1):
        t0 = time.time()
        rec = {'n': attempt}
        try:
            text, model = call([front_path, back_path], extra)
            raw['model'] = model
            rec['text'] = text[:500]
            tags, err = validate(_extract_json(text))
        except (requests.RequestException, KeyError, IndexError, ValueError) as e:
            tags, err = None, f'{e.__class__.__name__}: {str(e)[:200]}'
        rec['sec'] = round(time.time() - t0, 2)
        rec['error'] = err
        raw['attempts'].append(rec)
        if tags:
            raw['result'] = tags
            return {'status': 'ok', 'tags': tags, 'raw': raw}
        # 재시도 시 무엇이 틀렸는지 알려줌 (형식 오류 교정)
        extra = f'\n\n이전 답변 오류: {err}. 목록에 있는 값만 사용해 JSON 하나만 답하세요.'
    return {'status': 'failed', 'tags': None, 'raw': raw}


if __name__ == '__main__':
    # 단독 실행: python -m outfit.tagger front.jpg back.jpg
    import sys
    print(json.dumps(tag_outfit(sys.argv[1], sys.argv[2]), ensure_ascii=False, indent=2))

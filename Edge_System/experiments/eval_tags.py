"""F2 실험: LLM 옷 태그를 본인이 정리한 정답과 비교해 정확도를 수치로 낸다 (교수님 피드백 반영).

1) 정답 파일 만들기 (촬영된 세트 목록이 자동으로 채워짐, 이미 적은 정답은 유지)
     python experiments/eval_tags.py --init
   -> experiments/tag_truth.csv 를 열어 각 세트의 실제 옷(vocab.py 어휘)을 직접 적는다.
2) 평가
     python experiments/eval_tags.py                 # captures/*/tags.json 기준
     python experiments/eval_tags.py --pred tags_openai.json
3) (선택) 같은 사진으로 다시 태그 생성: 모델·프롬프트 비교용
     LLM_PROVIDER=openai python experiments/eval_tags.py --retag tags_openai.json
결과: experiments/results/tag_eval.md
"""
import argparse
import csv
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from outfit.vocab import FIELDS

EXP = ROOT / 'experiments'
CAPTURES = ROOT / 'captures'
TRUTH = EXP / 'tag_truth.csv'
KEYS = list(FIELDS.keys())
SIMILAR_KEYS = ['top_type', 'top_color', 'bottom_type', 'bottom_color']   # F3 유사 코디 판정에 쓰는 4개


def capture_ids():
    return sorted(p.name for p in CAPTURES.iterdir() if (p / 'front.jpg').exists()) if CAPTURES.exists() else []


def init_truth():
    existing = {}
    if TRUTH.exists():
        existing = {r['capture_id']: r for r in csv.DictReader(open(TRUTH, encoding='utf-8'))}
    with open(TRUTH, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=['capture_id'] + KEYS + ['memo'])
        w.writeheader()
        for cid in capture_ids():
            w.writerow(existing.get(cid, {'capture_id': cid}))
    print(f'{TRUTH} : {len(capture_ids())}세트. 빈 칸에 실제 옷을 적어 주세요.')
    print('허용 어휘: ' + json.dumps({k: v for k, v in FIELDS.items()}, ensure_ascii=False))


def retag(name):
    from outfit.tagger import tag_outfit
    for cid in capture_ids():
        d = CAPTURES / cid
        res = tag_outfit(d / 'front.jpg', d / 'back.jpg')
        (d / name).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding='utf-8')
        print(cid, res['status'], res['tags'])


def evaluate(pred_name):
    truth = [r for r in csv.DictReader(open(TRUTH, encoding='utf-8')) if r.get('top_type')]
    if not truth:
        sys.exit('tag_truth.csv 에 정답이 없습니다. --init 후 작성하세요.')
    per = {k: [0, 0] for k in KEYS}
    full = sim4 = failed = n = 0
    attempts, secs, wrong = [], [], []
    for r in truth:
        p = CAPTURES / r['capture_id'] / pred_name
        if not p.exists():
            continue
        res = json.loads(p.read_text(encoding='utf-8'))
        n += 1
        raw = res.get('raw', {})
        attempts.append(len(raw.get('attempts', [])))
        if raw.get('total_sec') is not None:
            secs.append(raw['total_sec'])
        if res['status'] != 'ok':
            failed += 1
            for k in KEYS:
                per[k][1] += 1
            wrong.append((r['capture_id'], '태그 실패', ''))
            continue
        pred = res['tags']
        ok_all = True
        for k in KEYS:
            t = (r.get(k) or '').strip()
            if k == 'outer_color' and (r.get('outer_type') or '') == '없음':
                t = ''
            hit = pred.get(k, '') == t
            per[k][0] += hit
            per[k][1] += 1
            if not hit:
                ok_all = False
                wrong.append((r['capture_id'], k, f'정답 {t or "(빈칸)"} / LLM {pred.get(k) or "(빈칸)"}'))
        full += ok_all
        sim4 += all(pred.get(k) == r[k] for k in SIMILAR_KEYS)

    pct = lambda a, b: f'{a / b * 100:.1f}% ({a}/{b})' if b else '-'
    type_hits = sum(per[k][0] for k in KEYS if k.endswith('_type'))
    type_tot = sum(per[k][1] for k in KEYS if k.endswith('_type'))
    color_hits = sum(per[k][0] for k in KEYS if k.endswith('_color'))
    color_tot = sum(per[k][1] for k in KEYS if k.endswith('_color'))
    md = [f'# F2 옷 태그 정확도 (예측 파일: {pred_name})', '',
          f'- 평가 세트: {n}개 (정답을 적은 세트 기준)',
          f'- 태그 생성 실패(형식 오류 재시도 후에도 실패, 네트워크 오류 포함): {failed}건',
          f'- 평균 시도 횟수: {sum(attempts) / len(attempts):.2f}회' if attempts else '- 평균 시도 횟수: -',
          f'- 평균 소요 시간: {sum(secs) / len(secs):.1f}초' if secs else '- 평균 소요 시간: -', '',
          '| 항목 | 정확도 |', '|---|---|']
    names = {'top_type': '상의 종류', 'top_color': '상의 색', 'bottom_type': '하의 종류',
             'bottom_color': '하의 색', 'outer_type': '아우터 종류', 'outer_color': '아우터 색'}
    for k in KEYS:
        md.append(f'| {names[k]} | {pct(*per[k])} |')
    md += [f'| **종류 3개 평균** | {pct(type_hits, type_tot)} |',
           f'| **색상 3개 평균** | {pct(color_hits, color_tot)} |',
           f'| **유사 코디 판정용 4개 모두 일치** | {pct(sim4, n)} |',
           f'| **6개 모두 일치** | {pct(full, n)} |', '',
           '## 틀린 항목', '', '| 세트 | 항목 | 내용 |', '|---|---|---|']
    md += [f'| {c} | {k} | {v} |' for c, k, v in wrong]
    out = EXP / 'results'
    out.mkdir(exist_ok=True)
    (out / 'tag_eval.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    print('\n'.join(md))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--init', action='store_true')
    ap.add_argument('--retag', metavar='NAME')
    ap.add_argument('--pred', default='tags.json')
    a = ap.parse_args()
    if a.init:
        init_truth()
    elif a.retag:
        retag(a.retag)
    else:
        evaluate(a.pred)

"""F1 실험: '정지 N초'와 '뒤돌기 판정 방식'을 정한 근거 만들기 (교수님 피드백 반영).

녹화할 때 outfit_capture.py 가 남긴 프레임별 관측 로그(experiments/logs/*.csv)를
CaptureFSM 에 다시 넣어, 같은 영상에 대해 N 값과 판정 모드만 바꿨을 때
세트가 몇 개 찍히는지(정상/오촬영/놓침)와 걸린 시간을 비교한다.
YOLO·얼굴 검출 결과는 로그에 저장돼 있으므로 다시 돌리지 않는다(빠르고, 조건이 완전히 같음).

준비: experiments/scenarios.csv
  log,scenario,expected_sets,note
  20261201_081500_normal1.csv,정상(앞-뒤),1,
  20261201_082000_pass1.csv,지나가기,0,
  20261201_082300_noturn1.csv,뒤돌지 않음,0,정면으로 서서 폰 보기

실행: python experiments/sweep_fsm.py   ->  experiments/results/fsm_sweep.md, .csv
"""
import argparse
import csv
import pathlib
import sys
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from outfit.capture_fsm import CaptureFSM, FsmConfig, Observation, MODES, EV_FRONT, EV_BACK, EV_CANCEL

EXP = ROOT / 'experiments'


def load_obs(path):
    """관측 로그 -> (Observation 목록, 손 제스처가 기록된 로그인지)"""
    obs, has_gesture = [], False
    with open(path, encoding='utf-8') as f:
        for r in csv.DictReader(f):
            box = None
            if r['x1'] not in ('', 'None'):
                box = tuple(float(r[k]) for k in ('x1', 'y1', 'x2', 'y2'))
            face = None if r['face'] == '' else r['face'] == '1'
            g = r.get('gesture')            # 예전 로그에는 열이 없음, 모델 없이 찍으면 'NA'
            if g is not None and g != 'NA':
                has_gesture = True
            obs.append(Observation(float(r['t']), int(r['W']), int(r['H']), box, int(r['n_person']), face,
                                   g if g not in (None, '', 'NA') else None))
    return obs, has_gesture


def simulate(obs, cfg):
    fsm = CaptureFSM(cfg)
    fronts, backs, cancels = [], [], []
    first_in_pos = None
    for o in obs:
        evs = fsm.update(o)
        if first_in_pos is None and fsm.status.in_position:
            first_in_pos = o.t
        for e in evs:
            {EV_FRONT: fronts, EV_BACK: backs, EV_CANCEL: cancels}.get(e, []).append(o.t)
    t_front = (fronts[0] - first_in_pos) if fronts and first_in_pos is not None else None
    t_set = (backs[0] - fronts[0]) if fronts and backs else None
    return {'fronts': len(fronts), 'sets': len(backs), 'cancels': len(cancels), 't_front': t_front, 't_set': t_set}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scenarios', default=str(EXP / 'scenarios.csv'))
    ap.add_argument('--n', default='0.5,1,1.5,2,3', help='비교할 N(초) 목록')
    args = ap.parse_args()

    rows = list(csv.DictReader(open(args.scenarios, encoding='utf-8')))
    if not rows:
        sys.exit('scenarios.csv 가 비어 있습니다.')
    loaded = {r['log']: load_obs(EXP / 'logs' / r['log']) for r in rows}
    logs = {k: v[0] for k, v in loaded.items()}
    n_values = [float(x) for x in args.n.split(',')]
    # gesture 모드는 손 제스처가 기록된 로그가 모두 있을 때만 비교 (공정한 비교를 위해)
    modes = [m for m in MODES if m != 'gesture' or all(v[1] for v in loaded.values())]
    if 'gesture' not in modes:
        print('[참고] 손 제스처가 기록되지 않은 로그가 있어 gesture 모드는 제외합니다.')

    out_rows = []
    summary = defaultdict(lambda: defaultdict(lambda: {'ok': 0, 'false': 0, 'miss': 0, 'cnt': 0, 't_front': [], 't_set': []}))
    for mode in modes:
        for n in n_values:
            for r in rows:
                res = simulate(logs[r['log']], FsmConfig(stable_sec=n, mode=mode))
                exp = int(r['expected_sets'])
                ok, false, miss = min(res['sets'], exp), max(res['sets'] - exp, 0), max(exp - res['sets'], 0)
                out_rows.append({'mode': mode, 'N': n, 'log': r['log'], 'scenario': r['scenario'],
                                 'expected': exp, **res, 'ok': ok, 'false': false, 'miss': miss})
                s = summary[(mode, n)][r['scenario']]
                s['ok'] += ok; s['false'] += false; s['miss'] += miss; s['cnt'] += 1
                if res['t_front'] is not None and exp:
                    s['t_front'].append(res['t_front'])
                if res['t_set'] is not None and exp:
                    s['t_set'].append(res['t_set'])

    res_dir = EXP / 'results'
    res_dir.mkdir(exist_ok=True)
    with open(res_dir / 'fsm_sweep.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        w.writeheader(); w.writerows(out_rows)

    scenarios = list(dict.fromkeys(r['scenario'] for r in rows))
    avg = lambda xs: f'{sum(xs) / len(xs):.1f}' if xs else '-'
    md = ['# F1 정지 시간(N)·뒤돌기 판정 방식 비교', '',
          '(gesture 모드의 N 은 뒷모습 안정 시간에만 적용, 앞모습은 손바닥 신호 후 촬영)', '',
          f'녹화 {len(rows)}건 ({", ".join(f"{s} {sum(1 for r in rows if r["scenario"] == s)}건" for s in scenarios)})', '',
          '| 모드 | N(초) | 정상 세트 | 오촬영 | 놓침 | 앞모습까지(초) | 앞→뒤(초) |',
          '|---|---|---|---|---|---|---|']
    for mode in modes:
        for n in n_values:
            sc = summary[(mode, n)]
            ok = sum(v['ok'] for v in sc.values())
            exp_total = sum(int(r['expected_sets']) for r in rows)
            false = sum(v['false'] for v in sc.values())
            miss = sum(v['miss'] for v in sc.values())
            tf = sum((v['t_front'] for v in sc.values()), [])
            ts = sum((v['t_set'] for v in sc.values()), [])
            md.append(f'| {mode} | {n:g} | {ok}/{exp_total} | {false} | {miss} | {avg(tf)} | {avg(ts)} |')
    md += ['', '## 시나리오별 오촬영 수', '', '| 모드 | N | ' + ' | '.join(scenarios) + ' |',
           '|---|---|' + '---|' * len(scenarios)]
    for mode in modes:
        for n in n_values:
            sc = summary[(mode, n)]
            md.append(f'| {mode} | {n:g} | ' + ' | '.join(
                f'{sc[s]["false"]}오/{sc[s]["miss"]}놓' for s in scenarios) + ' |')
    (res_dir / 'fsm_sweep.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    print('\n'.join(md))
    print(f'\n저장: {res_dir / "fsm_sweep.md"}, {res_dir / "fsm_sweep.csv"}')


if __name__ == '__main__':
    main()

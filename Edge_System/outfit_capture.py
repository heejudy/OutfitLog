"""Outfit Log Edge - 앞·뒤 자동 촬영(F1) + 옷 태그(F2) + 게시(1-4).

YOLOv5s(COCO 사전학습, 요구조건 1-1/1-2)로 person 을 검출하고,
CaptureFSM(outfit/capture_fsm.py)으로 '정지 -> 앞모습 -> 뒤돌기 -> 정지 -> 뒷모습'을 판정해
세트 1개를 1회만 게시한다. (기본 시스템의 '변화가 생길 때마다 게시'를 대체: 요구조건 1-3)

실행 예
  python outfit_capture.py                         # 노트북 카메라, 기본값(N=2초, motion_face)
  python outfit_capture.py --stable-sec 3 --mode motion
  python outfit_capture.py --record pass1.mp4      # 실험용: 영상은 ~/Desktop/OutfitLog_private/ 에 저장
  python outfit_capture.py --source exp/pass.mp4 --no-upload   # 녹화 영상으로 재현

매 프레임 관측값(박스, 얼굴, 상태)은 experiments/logs/<시각>.csv 에 기록된다.
이 로그를 experiments/sweep_fsm.py 에 넣으면 N 값과 판정 모드를 바꿔 오촬영 수를 비교할 수 있다.
"""
import argparse
import csv
import faulthandler
import json
import os
import pathlib
import signal
import subprocess
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime

import cv2
import torch

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from outfit.capture_fsm import (CaptureFSM, FsmConfig, Observation, MODES, EV_FRONT, EV_PROMPT,
                                EV_BACK, EV_CANCEL, EV_REARM)
from outfit.tagger import tag_outfit, provider_name

STUDENT_TAG = os.environ.get('STUDENT_TAG', '5649')   # 게시글 제목에 학번 뒤 4자리 표기
# 개인정보 보호: 녹화 영상은 프로젝트(저장소) 밖 개인 폴더에만 저장 -> git·서버·LLM 어디에도 올라가지 않음
PRIVATE_DIR = pathlib.Path(os.environ.get('OUTFIT_PRIVATE_DIR', '~/Desktop/OutfitLog_private')).expanduser()
LOG_FIELDS = ['frame', 't', 'W', 'H', 'n_person', 'x1', 'y1', 'x2', 'y2', 'conf', 'face',
              'state', 'in_position', 'reason', 'stable_for', 'moved', 'events']


# ---------------------------------------------------------------- 소리 안내
def speak(text, sound='Glass'):
    """macOS: 효과음 + 한국어 음성. 다른 OS 에서는 터미널 벨로 대체."""
    if sys.platform == 'darwin':
        subprocess.Popen(['afplay', f'/System/Library/Sounds/{sound}.aiff'])
        if text:
            subprocess.Popen(['say', '-v', os.environ.get('SAY_VOICE', 'Yuna'), text])
    else:
        print('\a' + text)


# ------------------------------------------------------------ 검출기 래퍼
class PersonDetector:
    def __init__(self, weights, conf=0.5, img_size=416):
        # 같은 폴더의 YOLOv5 코드(hubconf.py)로 로드 -> 인터넷 없이 로컬 가중치 사용
        self.model = torch.hub.load(str(ROOT), 'custom', path=str(weights), source='local', verbose=False)
        self.model.conf = conf
        self.model.classes = [0]          # COCO 80 클래스 중 person 만 사용
        self.img_size = img_size
        self.face = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')

    def __call__(self, frame):
        H, W = frame.shape[:2]
        res = self.model(frame[..., ::-1], size=self.img_size)  # BGR -> RGB
        det = res.xyxy[0].cpu().numpy()
        persons = [d for d in det if int(d[5]) == 0]
        big = [d for d in persons if (d[3] - d[1]) / H >= 0.30]
        if not persons:
            return None, 0, 0.0, None
        main = max(persons, key=lambda d: (d[2] - d[0]) * (d[3] - d[1]))
        box = tuple(float(v) for v in main[:4])
        return box, len(big), float(main[4]), self.has_face(frame, box)

    def has_face(self, frame, box):
        """person 박스 위쪽 35% 에서 정면 얼굴을 찾는다 (뒤돌면 검출되지 않음)."""
        x1, y1, x2, y2 = [int(v) for v in box]
        h = y2 - y1
        roi = frame[max(y1, 0):max(y1 + int(h * 0.35), 1), max(x1, 0):max(x2, 1)]
        if roi.size == 0:
            return False
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        min_side = max(int((x2 - x1) * 0.15), 20)
        faces = self.face.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(min_side, min_side))
        return len(faces) > 0


def crop_person(frame, box, pad=0.08, max_side=960):
    """사람 박스를 약간 여유 있게 잘라 게시·LLM 입력으로 사용."""
    H, W = frame.shape[:2]
    x1, y1, x2, y2 = box
    pw, ph = (x2 - x1) * pad, (y2 - y1) * pad
    x1, y1 = int(max(0, x1 - pw)), int(max(0, y1 - ph))
    x2, y2 = int(min(W, x2 + pw)), int(min(H, y2 + ph))
    img = frame[y1:y2, x1:x2]
    s = max_side / max(img.shape[:2])
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return img.copy()   # 원본 프레임 버퍼와 분리 (카메라가 버퍼를 재사용해도 안전)


# ---------------------------------------------------------------- 오버레이
def draw(frame, box, fsm, face, cfg):
    st = fsm.status
    color = {'IDLE': (0, 200, 255), 'TURN_WAIT': (255, 160, 0), 'DONE': (0, 200, 0)}[st.state]
    H, W = frame.shape[:2]
    # 촬영 위치 가이드 (중앙 영역)
    gx1, gx2 = int(W * (0.5 - cfg.center_zone)), int(W * (0.5 + cfg.center_zone))
    cv2.rectangle(frame, (gx1, int(H * cfg.margin)), (gx2, int(H * (1 - cfg.margin))), (120, 120, 120), 1)
    if box:
        cv2.rectangle(frame, (int(box[0]), int(box[1])), (int(box[2]), int(box[3])), color, 2)
    guide = {'IDLE': 'Face front and hold still', 'TURN_WAIT': 'Turn around and hold still',
             'DONE': 'Done - step away to re-arm'}
    lines = [f'{st.state}  stable {st.stable_for:.1f}/{cfg.stable_sec:.1f}s  mode={cfg.mode}',
             f'pos={st.reason}  face={face}  moved={st.moved}',
             guide[st.state]]
    for i, s in enumerate(lines):
        cv2.putText(frame, s, (10, 28 + 26 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
    # 진행 막대
    ratio = min(st.stable_for / cfg.stable_sec, 1.0) if cfg.stable_sec else 0
    cv2.rectangle(frame, (10, H - 20), (10 + int((W - 20) * ratio), H - 8), color, -1)


# -------------------------------------------------------------- 세트 마무리
def finalize_set(set_id, set_dir, created, uploader, args):
    """뒷모습 촬영 직후 별도 스레드에서 실행: 태그 생성 -> 게시 대기열 등록."""
    front, back = set_dir / 'front.jpg', set_dir / 'back.jpg'
    t0 = time.time()
    result = tag_outfit(front, back)
    result['raw']['total_sec'] = round(time.time() - t0, 2)
    (set_dir / 'tags.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    tags = result['tags'] or {}
    if result['status'] == 'ok':
        label = f"{tags['top_color']} {tags['top_type']} + {tags['bottom_color']} {tags['bottom_type']}"
        if tags['outer_type'] != '없음':
            label += f" + {tags['outer_color']} {tags['outer_type']}"
        print(f'[F2] 태그: {label}  ({result["raw"]["total_sec"]}초, 시도 {len(result["raw"]["attempts"])}회)')
    else:
        label = '태그 실패 - 사진만 게시'
        print(f'[F2] {label}: {result["raw"].get("error") or result["raw"]["attempts"][-1:]}')
    meta = {
        'uid': set_id,
        'title': f'{created:%m/%d} 착장 ({STUDENT_TAG})',
        'text': label,
        'created_date': created.isoformat(),
        'published_date': created.isoformat(),
        'tag_status': result['status'],
        'tag_raw': result['raw'],
        **{k: tags.get(k, '') for k in ('top_type', 'top_color', 'bottom_type', 'bottom_color',
                                        'outer_type', 'outer_color')},
    }
    (set_dir / 'meta.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')
    if uploader:
        uploader.enqueue(set_dir.name, front, back, meta)


# --------------------------------------------------------------------- 메인
def main():
    ap = argparse.ArgumentParser(description='Outfit Log 앞·뒤 자동 촬영')
    ap.add_argument('--source', default='0', help='카메라 번호 또는 영상 파일')
    ap.add_argument('--weights', default=str(ROOT / 'yolov5s.pt'))
    ap.add_argument('--stable-sec', type=float, default=2.0, help='N: 정지 판정 시간(초)')
    ap.add_argument('--mode', choices=MODES, default='motion_face', help='뒤돌기 판정 방식')
    ap.add_argument('--turn-timeout', type=float, default=15.0)
    ap.add_argument('--record', default='', help='녹화 파일 이름 (실험용, PRIVATE_DIR 에 저장)')
    ap.add_argument('--label', default='', help='실험 시나리오 이름 (로그 파일명에 붙음)')
    ap.add_argument('--no-upload', action='store_true', help='서버 게시 없이 로컬 저장만')
    ap.add_argument('--no-tag', action='store_true', help='LLM 태그 생략 (태그 실패로 게시)')
    ap.add_argument('--no-view', action='store_true', help='화면 창 없이 실행')
    ap.add_argument('--width', type=int, default=1280)
    ap.add_argument('--height', type=int, default=720)
    args = ap.parse_args()

    cfg = FsmConfig(stable_sec=args.stable_sec, mode=args.mode, turn_timeout_sec=args.turn_timeout)
    fsm = CaptureFSM(cfg)
    det = PersonDetector(args.weights)
    if args.no_tag:
        os.environ['LLM_PROVIDER'] = 'none'
    print(f'[Edge] FSM={cfg.as_dict()}')
    print(f'[Edge] LLM provider = {provider_name()}')

    uploader = None
    if not args.no_upload:
        from outfit.uploader import OutfitUploader
        uploader = OutfitUploader(ROOT / 'edge_queue')

    live = args.source.isdigit()
    cap = cv2.VideoCapture(int(args.source) if live else args.source)
    if live:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
    if not cap.isOpened():
        sys.exit(f'카메라/영상을 열 수 없습니다: {args.source}')
    fps = cap.get(cv2.CAP_PROP_FPS) or 30

    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    log_dir = ROOT / 'experiments' / 'logs'
    log_dir.mkdir(parents=True, exist_ok=True)
    name = f'{stamp}_{args.label}' if args.label else stamp
    log_path = log_dir / f'{name}.csv'
    log_f = open(log_path, 'w', newline='', encoding='utf-8')
    log = csv.DictWriter(log_f, fieldnames=LOG_FIELDS)
    log.writeheader()
    (log_dir / f'{name}.json').write_text(json.dumps({'source': args.source, 'fsm': cfg.as_dict()},
                                                     ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'[Edge] 관측 로그: {log_path}')

    # 실행 기록: 어떻게 끝났는지(정상 / 오류 / 강제 종료 신호) 파일로 남김
    run_log = open(log_dir / f'{name}_run.txt', 'a', encoding='utf-8')
    faulthandler.enable(file=run_log)            # 네이티브 크래시(segfault 등)도 기록

    def note(msg):
        line = f'{datetime.now():%H:%M:%S} {msg}'
        print(line)
        run_log.write(line + '\n')
        run_log.flush()

    def on_signal(signum, _frame):
        note(f'[Edge] 종료 신호 수신: {signal.Signals(signum).name} (외부에서 프로세스를 끝냄)')
        raise KeyboardInterrupt
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, on_signal)
    note(f'[Edge] 시작 source={args.source} mode={cfg.mode} N={cfg.stable_sec}')

    writer = None
    cap_dir = ROOT / 'captures'
    t_start = time.monotonic()
    frame_i = 0
    front_img, set_created, set_dir, set_id = None, None, None, None
    counts = {EV_FRONT: 0, EV_BACK: 0, EV_CANCEL: 0}

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if args.record and writer is None:
                record_path = PRIVATE_DIR / pathlib.Path(args.record).name   # 폴더를 적어도 이름만 사용
                PRIVATE_DIR.mkdir(parents=True, exist_ok=True)
                print(f'[Edge] 녹화 저장(개인 폴더): {record_path}')
                h, w = frame.shape[:2]
                writer = cv2.VideoWriter(str(record_path), cv2.VideoWriter_fourcc(*'mp4v'), 15 if live else fps, (w, h))
            if writer:
                writer.write(frame)

            t = (time.monotonic() - t_start) if live else frame_i / fps
            H, W = frame.shape[:2]
            box, n_person, conf, face = det(frame)
            events = fsm.update(Observation(t, W, H, box, n_person, face))
            st = fsm.status
            log.writerow({'frame': frame_i, 't': round(t, 3), 'W': W, 'H': H, 'n_person': n_person,
                          'x1': box and round(box[0], 1), 'y1': box and round(box[1], 1),
                          'x2': box and round(box[2], 1), 'y2': box and round(box[3], 1),
                          'conf': round(conf, 3), 'face': '' if face is None else int(face),
                          'state': st.state, 'in_position': int(st.in_position), 'reason': st.reason,
                          'stable_for': round(st.stable_for, 2), 'moved': int(st.moved),
                          'events': '|'.join(events)})
            if events or frame_i % 30 == 0:
                log_f.flush()   # 실행 중에도 로그를 확인할 수 있도록 주기적으로 기록

            for ev in events:
                print(f'[F1] t={t:6.1f}s  {ev}')
                if ev == EV_FRONT:
                    counts[EV_FRONT] += 1
                    front_img = crop_person(frame, box)
                    set_created = datetime.now().astimezone()
                    # 앞모습은 찍는 즉시 저장 -> 뒷모습 전에 프로그램이 끝나도 사진이 남음
                    set_id = f'{set_created:%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}'
                    set_dir = cap_dir / set_id
                    set_dir.mkdir(parents=True, exist_ok=True)
                    ok_w = cv2.imwrite(str(set_dir / 'front.jpg'), front_img, [cv2.IMWRITE_JPEG_QUALITY, 90])
                    note(f'[F1] 앞모습 저장 {"OK" if ok_w else "실패"}: {set_dir / "front.jpg"}')
                elif ev == EV_PROMPT:
                    speak('뒤로 돌아 주세요')
                elif ev == EV_BACK:
                    counts[EV_BACK] += 1
                    ok_w = cv2.imwrite(str(set_dir / 'back.jpg'), crop_person(frame, box), [cv2.IMWRITE_JPEG_QUALITY, 90])
                    note(f'[F1] 뒷모습 저장 {"OK" if ok_w else "실패"} -> 세트 완료: {set_dir}')
                    speak('', sound='Hero')
                    threading.Thread(target=finalize_set, args=(set_id, set_dir, set_created, uploader, args),
                                     daemon=False).start()
                elif ev == EV_CANCEL:
                    counts[EV_CANCEL] += 1
                    if set_dir is not None:   # 뒷모습 없이 취소된 앞모습은 따로 표시
                        (set_dir / 'CANCELLED').write_text('뒷모습 촬영 시간 초과', encoding='utf-8')
                    note('[F1] 세트 취소 (뒷모습 시간 초과)')
                    speak('촬영을 취소했어요', sound='Basso')

            if not args.no_view:
                view = frame.copy()
                draw(view, box, fsm, face, cfg)
                cv2.imshow('Outfit Log (q: quit)', view)
                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break
            frame_i += 1
    except KeyboardInterrupt:
        note('[Edge] 중단됨 (Ctrl-C 또는 종료 신호)')
    except Exception:
        note('[Edge] 오류로 종료:\n' + traceback.format_exc())
        raise
    finally:
        cap.release()
        if writer:
            writer.release()
        log_f.close()
        cv2.destroyAllWindows()
        note(f'[Edge] 종료: 앞 {counts[EV_FRONT]}회, 세트 {counts[EV_BACK]}개, 취소 {counts[EV_CANCEL]}회, '
             f'{frame_i}프레임 / 로그 {log_path}')
        for th in threading.enumerate():
            if th is not threading.current_thread() and not th.daemon:
                th.join(timeout=60)
        if uploader and not uploader.wait_until_flushed(30):
            print(f'[Edge] 미전송 {uploader.pending_count()}건은 edge_queue/ 에 보관 -> 다음 실행 시 재전송')


if __name__ == '__main__':
    main()

"""Outfit Log Edge - 앞·뒤 자동 촬영(F1) + 옷 태그(F2) + 게시(1-4).

YOLOv5s(COCO 사전학습, 요구조건 1-1/1-2)로 person 을 검출하고,
CaptureFSM(outfit/capture_fsm.py)으로 '정지 -> 앞모습 -> 뒤돌기 -> 정지 -> 뒷모습'을 판정해
세트 1개를 1회만 게시한다. (기본 시스템의 '변화가 생길 때마다 게시'를 대체: 요구조건 1-3)

실행 예
  python outfit_capture.py                         # 노트북 카메라, 기본값(N=2초, motion_face)
  python outfit_capture.py --stable-sec 3 --mode motion
  python outfit_capture.py --mode gesture          # 손바닥을 보이면 2초 뒤 앞모습 촬영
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

# YOLOv5 가 실행 중 패키지를 자동 설치하지 않도록 함 (실행 중 OpenCV 버전이 바뀌는 것 방지)
os.environ.setdefault('YOLOv5_AUTOINSTALL', 'false')

import cv2
import numpy as np
import torch

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from outfit.capture_fsm import (CaptureFSM, FsmConfig, Observation, MODES, EV_FRONT, EV_PROMPT,
                                EV_BACK, EV_CANCEL, EV_REARM, EV_ARM, EV_DISARM)
from outfit.tagger import tag_outfit, provider_name
from outfit.vocab import outfit_label

STUDENT_TAG = os.environ.get('STUDENT_TAG', '5649')   # 게시글 제목에 학번 뒤 4자리 표기
# 개인정보 보호: 녹화 영상은 프로젝트(저장소) 밖 개인 폴더에만 저장 -> git·서버·LLM 어디에도 올라가지 않음
PRIVATE_DIR = pathlib.Path(os.environ.get('OUTFIT_PRIVATE_DIR', '~/Desktop/OutfitLog_private')).expanduser()
GESTURE_MODEL = ROOT / 'weights' / 'gesture_recognizer.task'
LOG_FIELDS = ['frame', 't', 'W', 'H', 'n_person', 'x1', 'y1', 'x2', 'y2', 'conf', 'face', 'gesture',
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


class HandGesture:
    """MediaPipe 손 제스처 인식 (Open_Palm, Victory, Thumb_Up 등 7종).

    전신이 보이도록 멀리 서면 손이 작아 전체 화면에서는 잘 잡히지 않는다.
    그래서 YOLO person 박스의 상반신 주변(손을 든 위치 포함)만 잘라 넣는다.
    """

    def __init__(self, model_path, min_score=0.5):
        from mediapipe.tasks.python import BaseOptions, vision   # gesture 를 쓸 때만 불러옴
        import mediapipe as mp
        self._mp = mp
        opts = vision.GestureRecognizerOptions(
            base_options=BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.IMAGE, num_hands=2,
            min_hand_detection_confidence=0.4, min_hand_presence_confidence=0.4)
        self.rec = vision.GestureRecognizer.create_from_options(opts)
        self.min_score = min_score

    def __call__(self, frame, box):
        if box is None:
            return None
        H, W = frame.shape[:2]
        x1, y1, x2, y2 = box
        bw, bh = x2 - x1, y2 - y1
        cx1, cx2 = int(max(0, x1 - bw * 0.6)), int(min(W, x2 + bw * 0.6))   # 옆으로 뻗은 손
        cy1, cy2 = int(max(0, y1 - bh * 0.25)), int(min(H, y1 + bh * 0.70))  # 머리 위 ~ 허리 아래
        roi = frame[cy1:cy2, cx1:cx2]
        if roi.size == 0:
            return None
        rgb = cv2.cvtColor(roi, cv2.COLOR_BGR2RGB)
        res = self.rec.recognize(self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb.copy()))
        best = None
        for hand in res.gestures:
            g = hand[0]
            if g.category_name != 'None' and g.score >= self.min_score and (best is None or g.score > best.score):
                best = g
        return best.category_name if best else None


def save_jpg(path, img, quality=90):
    """JPEG 저장. cv2.imwrite 를 쓰지 않는 이유:
    YOLOv5(utils/general.py)는 이 폴더에서 실행된 스크립트의 cv2.imwrite 를 인자 2개짜리 함수로 바꿔치기해서
    품질 인자를 넘기면 TypeError 로 프로그램이 꺼졌다 (test3~test5). 인코딩 후 직접 쓰면 한글 경로도 안전하다."""
    ok, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if ok:
        buf.tofile(str(path))
    return bool(ok)


# 머리 가림 타원 (사람 박스 높이 h·너비 w 기준). 서 있는 전신에서 머리는 위 ~13% 이므로 여유를 둠
HEAD_CY = 0.075     # 타원 중심: 박스 위에서 0.075h 아래
HEAD_RY = 0.105     # 세로 반지름 0.105h -> 박스 위 0.03h ~ 0.18h 를 덮음 (머리카락이 박스 밖으로 나가도 가림)
HEAD_RX = (0.08, 0.30)   # 가로 반지름 = max(0.08h, 0.30w) -> 고개를 조금 돌리거나 박스가 넓어도 덮음


def head_ellipse(box):
    """박스 좌표계의 머리 가림 타원 (center, axes) 을 돌려줌."""
    bx1, by1, bx2, by2 = box
    bw, bh = bx2 - bx1, by2 - by1
    center = ((bx1 + bx2) / 2, by1 + bh * HEAD_CY)
    axes = (max(bh * HEAD_RX[0], bw * HEAD_RX[1]), bh * HEAD_RY)
    return center, axes


def hide_head(img, center, axes):
    """img 위 머리 위치에 배경과 비슷한 색의 타원을 덮어 얼굴을 가린다.
    얼굴 검출 결과에 의존하지 않고 박스 비율로 항상 가리므로 검출이 놓쳐도 얼굴이 남지 않는다."""
    h = img.shape[0]
    top = img[:max(1, h // 20)].reshape(-1, 3)              # 사진 맨 위 띠 = 대부분 배경(벽)
    color = tuple(int(c) for c in np.median(top, axis=0))
    cv2.ellipse(img, (int(center[0]), int(center[1])), (int(axes[0]), int(axes[1])),
                0, 0, 360, color, -1, cv2.LINE_AA)
    return img


def crop_person(frame, box, pad=0.08, max_side=960, hide_face=True):
    """사람 박스를 약간 여유 있게 잘라 게시·LLM 입력으로 사용.
    개인정보: 기본으로 머리 부분을 타원으로 가린 사진만 저장 -> LLM·서버·앱 어디에도 얼굴이 가지 않음."""
    H, W = frame.shape[:2]
    bx1, by1, bx2, by2 = box
    pw, ph = (bx2 - bx1) * pad, (by2 - by1) * pad
    x1, y1 = int(max(0, bx1 - pw)), int(max(0, by1 - ph))
    x2, y2 = int(min(W, bx2 + pw)), int(min(H, by2 + ph))
    img = frame[y1:y2, x1:x2].copy()
    if hide_face:
        (cx, cy), axes = head_ellipse(box)
        hide_head(img, (cx - x1, cy - y1), axes)
    s = max_side / max(img.shape[:2])
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return img.copy()   # 원본 프레임 버퍼와 분리 (카메라가 버퍼를 재사용해도 안전)


# ---------------------------------------------------------------- 오버레이
def draw(frame, box, fsm, face, cfg, gesture=None):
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
    if cfg.mode == 'gesture' and st.state == 'IDLE':
        guide['IDLE'] = {'countdown': f'Lower your hand... {st.countdown:.1f}s',
                         'hand_down': 'Hand down and hold still'}.get(st.reason, 'Show your palm to start')
    lines = [f'{st.state}  stable {st.stable_for:.1f}/{cfg.stable_sec:.1f}s  mode={cfg.mode}',
             f'pos={st.reason}  face={face}  moved={st.moved}' + (f'  hand={gesture}' if cfg.mode == 'gesture' else ''),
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
        label = outfit_label(tags)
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
    ap.add_argument('--gesture', default='Open_Palm',
                    help='gesture 모드에서 촬영 신호로 쓸 제스처 (쉼표로 여러 개, 예: Open_Palm,Victory)')
    ap.add_argument('--gesture-delay', type=float, default=2.0, help='신호 후 촬영까지 대기(초)')
    ap.add_argument('--gesture-model', default=str(GESTURE_MODEL))
    ap.add_argument('--record', default='', help='녹화 파일 이름 (실험용, PRIVATE_DIR 에 저장)')
    ap.add_argument('--label', default='', help='실험 시나리오 이름 (로그 파일명에 붙음)')
    ap.add_argument('--no-upload', action='store_true', help='서버 게시 없이 로컬 저장만')
    ap.add_argument('--no-tag', action='store_true', help='LLM 태그 생략 (태그 실패로 게시)')
    ap.add_argument('--no-view', action='store_true', help='화면 창 없이 실행')
    ap.add_argument('--keep-face', action='store_true', help='얼굴 가림 끄기 (기본: 머리 부분을 가린 사진만 저장)')
    ap.add_argument('--rotate', choices=['0', 'cw', 'ccw', '180'], default='0',
                    help='노트북을 세로로 세워 쓸 때 화면을 바로 세움 (cw: 시계 방향 90도, ccw: 반시계 90도)')
    ap.add_argument('--width', type=int, default=1280)
    ap.add_argument('--height', type=int, default=720)
    args = ap.parse_args()

    cfg = FsmConfig(stable_sec=args.stable_sec, mode=args.mode, turn_timeout_sec=args.turn_timeout,
                    gesture_names=tuple(g.strip() for g in args.gesture.split(',') if g.strip()),
                    gesture_delay_sec=args.gesture_delay)
    fsm = CaptureFSM(cfg)
    det = PersonDetector(args.weights)
    # 손 제스처: gesture 모드에서는 필수, 다른 모드에서도 모델이 있으면 로그에 기록 (같은 녹화로 모드 비교용)
    hands = None
    if pathlib.Path(args.gesture_model).exists():
        hands = HandGesture(args.gesture_model)
    elif cfg.mode == 'gesture':
        sys.exit(f'제스처 모델이 없습니다: {args.gesture_model}  (README 의 다운로드 명령 참고)')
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
    rotate_code = {'cw': cv2.ROTATE_90_CLOCKWISE, 'ccw': cv2.ROTATE_90_COUNTERCLOCKWISE,
                   '180': cv2.ROTATE_180}.get(args.rotate)

    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    log_dir = ROOT / 'experiments' / 'logs'
    log_dir.mkdir(parents=True, exist_ok=True)
    name = f'{stamp}_{args.label}' if args.label else stamp
    log_path = log_dir / f'{name}.csv'
    log_f = open(log_path, 'w', newline='', encoding='utf-8')
    log = csv.DictWriter(log_f, fieldnames=LOG_FIELDS)
    log.writeheader()
    (log_dir / f'{name}.json').write_text(json.dumps({'source': args.source, 'rotate': args.rotate, 'fsm': cfg.as_dict()},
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
    note(f'[Edge] 시작 source={args.source} mode={cfg.mode} N={cfg.stable_sec} rotate={args.rotate}')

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
            if rotate_code is not None:
                frame = cv2.rotate(frame, rotate_code)   # 세로 화면: 사람이 바로 선 상태로 검출·저장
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
            gesture = hands(frame, box) if hands else None
            events = fsm.update(Observation(t, W, H, box, n_person, face, gesture))
            st = fsm.status
            log.writerow({'frame': frame_i, 't': round(t, 3), 'W': W, 'H': H, 'n_person': n_person,
                          'x1': box and round(box[0], 1), 'y1': box and round(box[1], 1),
                          'x2': box and round(box[2], 1), 'y2': box and round(box[3], 1),
                          'conf': round(conf, 3), 'face': '' if face is None else int(face),
                          'gesture': gesture or ('' if hands else 'NA'),
                          'state': st.state, 'in_position': int(st.in_position), 'reason': st.reason,
                          'stable_for': round(st.stable_for, 2), 'moved': int(st.moved),
                          'events': '|'.join(events)})
            if events or frame_i % 30 == 0:
                log_f.flush()   # 실행 중에도 로그를 확인할 수 있도록 주기적으로 기록

            for ev in events:
                print(f'[F1] t={t:6.1f}s  {ev}')
                if ev == EV_FRONT:
                    counts[EV_FRONT] += 1
                    front_img = crop_person(frame, box, hide_face=not args.keep_face)
                    set_created = datetime.now().astimezone()
                    # 앞모습은 찍는 즉시 저장 -> 뒷모습 전에 프로그램이 끝나도 사진이 남음
                    set_id = f'{set_created:%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}'
                    set_dir = cap_dir / set_id
                    set_dir.mkdir(parents=True, exist_ok=True)
                    ok_w = save_jpg(set_dir / 'front.jpg', front_img)
                    note(f'[F1] 앞모습 저장 {"OK" if ok_w else "실패"}: {set_dir / "front.jpg"}')
                elif ev == EV_ARM:
                    note(f'[F1] 손바닥 신호 -> {cfg.gesture_delay_sec:g}초 뒤 촬영')
                    speak('손을 내려 주세요', sound='Tink')
                elif ev == EV_DISARM:
                    note('[F1] 촬영 예약 취소 (시간 안에 자세를 잡지 못함)')
                    speak('', sound='Basso')
                elif ev == EV_PROMPT:
                    speak('뒤로 돌아 주세요')
                elif ev == EV_BACK:
                    counts[EV_BACK] += 1
                    ok_w = save_jpg(set_dir / 'back.jpg', crop_person(frame, box, hide_face=not args.keep_face))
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
                draw(view, box, fsm, face, cfg, gesture)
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

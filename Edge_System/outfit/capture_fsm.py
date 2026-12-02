"""F1. 앞·뒤 자동 촬영 상태 머신.

카메라·YOLO 와 분리된 순수 로직이다. 프레임마다 관측값(Observation)을 넣으면
발생한 이벤트를 돌려준다. 그래서
  - 실시간 촬영(outfit_capture.py)
  - 녹화한 관측 로그를 파라미터만 바꿔 다시 돌리는 실험(experiments/sweep_fsm.py)
  - 단위 테스트(tests_outfit/test_capture_fsm.py)
가 모두 같은 코드를 사용한다.

상태 흐름
  IDLE ──(위치·여백 조건 + 박스 N초 안정 [+ 얼굴 보임])──▶ 앞모습 촬영(FRONT)
       ──▶ TURN_WAIT (소리 안내 "뒤로 돌아 주세요")
            ├─(움직임 감지 후 다시 N초 안정 [+ 얼굴 안 보임], 최소 대기 경과)──▶ 뒷모습 촬영(BACK) ──▶ DONE
            └─(turn_timeout 초 안에 못 찍으면)──▶ 취소(CANCEL) ──▶ DONE
  DONE ──(사람이 촬영 위치를 leave_sec 초 이상 벗어나면)──▶ IDLE   (= 한 번 서 있는 동안 1세트만 게시)

판정 모드(mode) - 오촬영 실험용
  'stable'        : 뒤돌기 판정 없이 안정 시간만 다시 기다림 (가장 단순, 안 돌아도 찍힘)
  'motion'        : 앞모습 촬영 뒤 박스 변화(움직임)를 먼저 본 다음 다시 안정되면 촬영
  'motion_face'   : motion + 앞모습은 얼굴이 보일 때, 뒷모습은 얼굴이 안 보일 때만 촬영
  'gesture'       : 손바닥(Open_Palm)을 gesture_hold_sec 동안 보이면 '촬영 예약'(ARMED) ->
                    gesture_delay_sec 뒤 손을 내리고 잠깐(gesture_stable_sec) 멈추면 앞모습 촬영.
                    서 있기만 해서는 찍히지 않으므로 지나가기·폰 보기 오촬영을 막는다.
                    뒷모습은 손을 보여줄 수 없으므로 motion 과 같은 방식(움직임 후 N초 안정)으로 판정.

상태 이유 코드(reason, 화면·로그 표기)
  OK 위치 조건 만족 / no_person 사람 없음 / multi_person 여러 명 / cut_off 머리·발 잘림
  too_far 너무 멂 / too_near 너무 가까움 / off_center 중앙 아님
  no_face_front 앞모습인데 얼굴 안 보임 / face_on_back 뒷모습인데 얼굴 보임 / wait_turn 회전(움직임) 대기
  wait_palm 손바닥 신호 대기 / countdown 예약 후 대기 중 / hand_down 손을 내리고 멈추기 대기
"""
from dataclasses import dataclass, field, asdict
from typing import List, Optional, Tuple

IDLE, TURN_WAIT, DONE = 'IDLE', 'TURN_WAIT', 'DONE'
EV_FRONT, EV_PROMPT, EV_BACK, EV_CANCEL, EV_REARM = 'FRONT', 'PROMPT_TURN', 'BACK', 'CANCEL', 'REARM'
EV_ARM, EV_DISARM = 'ARMED', 'DISARM'
MODES = ('stable', 'motion', 'motion_face', 'gesture')


@dataclass
class FsmConfig:
    stable_sec: float = 2.0          # N: 박스가 이 시간 동안 안정되면 촬영
    mode: str = 'motion_face'
    # 촬영 위치·여백 조건 (프레임 대비 비율)
    margin: float = 0.02             # 박스가 위·아래 가장자리에서 떨어져야 하는 최소 여백 (머리·발 잘림 방지)
    min_h: float = 0.55              # 박스 높이 / 프레임 높이 하한 (너무 멀리 섬)
    max_h: float = 0.97              # 상한 (너무 가까이 섬)
    center_zone: float = 0.20        # 박스 중심이 화면 중앙 ±20% 안
    # 안정 판정 허용 오차
    tol_center: float = 0.03         # 중심 이동 / 프레임 크기
    tol_h: float = 0.05              # 높이 변화율
    tol_w: float = 0.10              # 너비 변화율 (팔 움직임이 있어 높이보다 느슨하게)
    # 뒤돌기
    turn_min_sec: float = 1.0        # 안내 후 최소 대기
    turn_timeout_sec: float = 15.0   # 이 안에 뒷모습을 못 찍으면 세트 취소
    motion_w: float = 0.12           # 앞모습 촬영 박스 대비 너비 변화율이 이 이상이면 '움직임'
    motion_center: float = 0.04      # 또는 중심 이동이 이 이상이면 '움직임'
    leave_sec: float = 2.0           # DONE 후 재무장: 위치를 벗어난 시간
    # 손바닥 신호 (mode='gesture')
    gesture_names: Tuple[str, ...] = ('Open_Palm',)   # 촬영 신호로 인정할 제스처
    gesture_hold_sec: float = 0.3    # 이 시간 이상 연속으로 보여야 신호로 인정 (순간 오검출 방지)
    gesture_gap_sec: float = 0.3     # 이 시간 이하로 끊긴 것은 연속으로 봄 (프레임 누락 허용)
    gesture_delay_sec: float = 2.0   # 신호 후 이 시간 동안 손 내리고 자세 잡기
    gesture_stable_sec: float = 0.5  # 대기 후 손을 내린 상태로 이 시간 멈추면 앞모습 촬영
    gesture_window_sec: float = 8.0  # 대기 후 이 시간 안에 못 찍으면 예약 취소

    def as_dict(self):
        return asdict(self)


@dataclass
class Observation:
    t: float                                  # 초 (실시간: 경과 시간, 녹화 재생: frame/fps)
    W: int
    H: int
    box: Optional[Tuple[float, float, float, float]] = None  # 주 인물 person 박스 (x1, y1, x2, y2)
    n_person: int = 0                         # 화면 안 '큰' 사람 수 (높이 30% 이상)
    face: Optional[bool] = None               # 주 인물 박스 상단에서 정면 얼굴 검출 여부
    gesture: Optional[str] = None             # 손 제스처 이름 (예: 'Open_Palm', 'Victory'), 없으면 None


@dataclass
class FsmStatus:
    state: str
    in_position: bool
    reason: str
    stable_for: float
    moved: bool
    countdown: float = 0.0           # gesture: 예약 후 남은 대기 시간


class CaptureFSM:
    def __init__(self, cfg: FsmConfig = None):
        self.cfg = cfg or FsmConfig()
        assert self.cfg.mode in MODES, self.cfg.mode
        self.state = IDLE
        self._anchor = None        # 안정 판정 기준 박스
        self._stable_t0 = None     # 기준 박스가 정해진 시각
        self._front_box = None
        self._prompt_t = None
        self._moved = False
        self._out_t0 = None        # DONE 상태에서 위치를 벗어나기 시작한 시각
        self._g_t0 = None          # 손바닥이 연속으로 보이기 시작한 시각
        self._g_last = None        # 손바닥을 마지막으로 본 시각
        self._armed_t = None       # 촬영 예약 시각 (gesture)
        self.status = FsmStatus(IDLE, False, '', 0.0, False)

    # ------------------------------------------------------------ 위치 조건
    def check_position(self, o: Observation):
        c = self.cfg
        if o.box is None:
            return False, 'no_person'
        if o.n_person > 1:
            return False, 'multi_person'
        x1, y1, x2, y2 = o.box
        h = (y2 - y1) / o.H
        cx = (x1 + x2) / 2 / o.W
        if y1 / o.H < c.margin or (o.H - y2) / o.H < c.margin:
            return False, 'cut_off'
        if h < c.min_h:
            return False, 'too_far'
        if h > c.max_h:
            return False, 'too_near'
        if abs(cx - 0.5) > c.center_zone:
            return False, 'off_center'
        return True, 'OK'

    @staticmethod
    def _diff(a, b, W, H):
        """두 박스의 (중심 이동 비율, 너비 변화율, 높이 변화율)."""
        acx, acy = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
        bcx, bcy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        dc = max(abs(acx - bcx) / W, abs(acy - bcy) / H)
        aw, ah = a[2] - a[0], a[3] - a[1]
        bw, bh = b[2] - b[0], b[3] - b[1]
        return dc, abs(bw - aw) / max(aw, 1), abs(bh - ah) / max(ah, 1)

    def _update_stability(self, o: Observation, in_pos: bool) -> float:
        if not in_pos:
            self._anchor, self._stable_t0 = None, None
            return 0.0
        if self._anchor is None:
            self._anchor, self._stable_t0 = o.box, o.t
            return 0.0
        dc, dw, dh = self._diff(self._anchor, o.box, o.W, o.H)
        c = self.cfg
        if dc > c.tol_center or dw > c.tol_w or dh > c.tol_h:
            self._anchor, self._stable_t0 = o.box, o.t   # 흔들림 -> 기준 재설정
            return 0.0
        return o.t - self._stable_t0

    def _reset_stability(self):
        self._anchor, self._stable_t0 = None, None

    # -------------------------------------------------------------- 메인
    def update(self, o: Observation) -> List[str]:
        c = self.cfg
        events = []
        in_pos, reason = self.check_position(o)
        stable_for = self._update_stability(o, in_pos)
        use_face = c.mode == 'motion_face'

        countdown = 0.0
        if self.state == IDLE and c.mode == 'gesture':
            reason, countdown = self._idle_gesture(o, in_pos, stable_for, reason, events)
        elif self.state == IDLE:
            face_ok = (o.face is True) if use_face else True
            if in_pos and stable_for >= c.stable_sec and face_ok:
                events += [EV_FRONT, EV_PROMPT]
                self.state = TURN_WAIT
                self._front_box = o.box
                self._prompt_t = o.t
                self._moved = False
                self._reset_stability()
            elif in_pos and stable_for >= c.stable_sec and not face_ok:
                reason = 'no_face_front'

        elif self.state == TURN_WAIT:
            elapsed = o.t - self._prompt_t
            if c.mode in ('motion', 'motion_face', 'gesture') and not self._moved:
                if o.box is None or not in_pos:
                    self._moved = True             # 회전 중 박스가 잠깐 사라지거나 조건을 벗어남
                else:
                    dc, dw, _ = self._diff(self._front_box, o.box, o.W, o.H)
                    if dw >= c.motion_w or dc >= c.motion_center:
                        self._moved = True
                if self._moved:
                    self._reset_stability()        # 움직임 이후부터 다시 N초 안정
                    stable_for = 0.0
            moved_ok = self._moved or c.mode == 'stable'
            face_ok = (o.face is False) if use_face else True
            if elapsed > c.turn_timeout_sec:
                events.append(EV_CANCEL)
                self.state = DONE
                self._out_t0 = None
            elif (in_pos and moved_ok and elapsed >= c.turn_min_sec
                  and stable_for >= c.stable_sec and face_ok):
                events.append(EV_BACK)
                self.state = DONE
                self._out_t0 = None
            elif in_pos and moved_ok and stable_for >= c.stable_sec and not face_ok:
                reason = 'face_on_back'
            elif not moved_ok:
                reason = 'wait_turn'

        elif self.state == DONE:
            if in_pos:
                self._out_t0 = None
            else:
                if self._out_t0 is None:
                    self._out_t0 = o.t
                if o.t - self._out_t0 >= c.leave_sec:
                    events.append(EV_REARM)
                    self.state = IDLE
                    self._reset_stability()
                    self._armed_t = None

        self.status = FsmStatus(self.state, in_pos, reason, stable_for, self._moved, countdown)
        return events

    # ------------------------------------------------------ 손바닥 신호
    def _palm_held(self, o: Observation) -> bool:
        """손바닥이 gesture_hold_sec 이상 (짧은 끊김 허용) 연속으로 보였는지."""
        c = self.cfg
        seen = o.box is not None and o.n_person <= 1 and o.gesture in c.gesture_names
        if seen:
            if self._g_last is None or o.t - self._g_last > c.gesture_gap_sec:
                self._g_t0 = o.t
            self._g_last = o.t
            return o.t - self._g_t0 >= c.gesture_hold_sec
        if self._g_last is not None and o.t - self._g_last > c.gesture_gap_sec:
            self._g_t0 = self._g_last = None
        return False

    def _arm(self, t):
        self._armed_t = t
        self._g_t0 = self._g_last = None
        self._reset_stability()

    def _idle_gesture(self, o, in_pos, stable_for, reason, events):
        c = self.cfg
        if self._armed_t is None:
            if self._palm_held(o):
                self._arm(o.t)
                events.append(EV_ARM)
                return 'countdown', c.gesture_delay_sec
            return (reason if not in_pos else 'wait_palm'), 0.0
        waited = o.t - self._armed_t
        if waited < c.gesture_delay_sec:
            return 'countdown', c.gesture_delay_sec - waited
        if waited > c.gesture_delay_sec + c.gesture_window_sec:
            self._armed_t = None
            events.append(EV_DISARM)
            return 'wait_palm', 0.0
        hand_down = o.gesture is None      # 손이 어떤 제스처로도 안 보여야 함 (내리는 중 Thumb_Up 등 제외)
        if in_pos and hand_down and stable_for >= c.gesture_stable_sec:
            events += [EV_FRONT, EV_PROMPT]
            self.state = TURN_WAIT
            self._front_box = o.box
            self._prompt_t = o.t
            self._moved = False
            self._armed_t = None
            self._reset_stability()
            return reason, 0.0
        if not hand_down:
            self._reset_stability()          # 손이 완전히 사라진 뒤부터 멈춘 시간을 잼
        return (reason if not in_pos else 'hand_down'), 0.0

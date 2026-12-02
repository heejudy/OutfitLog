"""F1 상태 머신 단위 테스트 (카메라 없이 가상 관측값으로 시나리오 재현).

실행: cd Edge_System && python -m unittest discover -s tests_outfit
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from outfit.capture_fsm import (CaptureFSM, FsmConfig, Observation, EV_FRONT, EV_BACK,
                                EV_CANCEL, EV_REARM, EV_ARM, EV_DISARM)

W, H, FPS = 1280, 720, 10
FRONT = (540, 60, 740, 690)     # 화면 중앙, 키 ~87%
SIDE = (585, 60, 695, 690)      # 옆으로 돈 순간: 너비가 크게 줄어듦
BACK = (545, 60, 735, 690)


def run(fsm, segments):
    """segments: [(초, box, face[, gesture]), ...] -> 발생 이벤트 [(t, ev)]"""
    t, out = 0.0, []
    for seg in segments:
        dur, box, face = seg[:3]
        gesture = seg[3] if len(seg) > 3 else None
        for _ in range(int(dur * FPS)):
            n = 0 if box is None else 1
            for ev in fsm.update(Observation(t, W, H, box, n, face, gesture)):
                out.append((round(t, 1), ev))
            t += 1 / FPS
    return out


def names(events):
    return [e for _, e in events]


class CaptureFsmTest(unittest.TestCase):

    def test_front_turn_back_one_set(self):
        fsm = CaptureFSM(FsmConfig(stable_sec=2.0, mode='motion_face'))
        ev = run(fsm, [(3, FRONT, True), (1, SIDE, None), (3, BACK, False), (5, BACK, False)])
        self.assertEqual(names(ev), [EV_FRONT, 'PROMPT_TURN', EV_BACK])

    def test_standing_still_posts_only_once(self):
        """기본 시스템과 달리 계속 서 있어도 세트 1개만 (DONE 에서 대기)"""
        fsm = CaptureFSM(FsmConfig(stable_sec=2.0, mode='motion'))
        ev = run(fsm, [(3, FRONT, True), (1, SIDE, None), (60, BACK, False)])
        self.assertEqual(names(ev).count(EV_BACK), 1)
        self.assertEqual(names(ev).count(EV_FRONT), 1)

    def test_walking_past_is_not_captured(self):
        """화면 앞을 지나가기: 박스가 계속 움직여 안정 조건을 만족하지 못함"""
        fsm = CaptureFSM(FsmConfig(stable_sec=1.0))
        t, events = 0.0, []
        for i in range(40):
            x = 100 + i * 30
            events += fsm.update(Observation(t, W, H, (x, 60, x + 200, 690), 1, True))
            t += 0.1
        self.assertEqual(events, [])

    def test_no_turn_stable_mode_false_capture(self):
        """'stable' 모드는 뒤돌지 않고 서 있어도 뒷모습으로 찍힘 (오촬영 재현)"""
        fsm = CaptureFSM(FsmConfig(stable_sec=2.0, mode='stable'))
        ev = run(fsm, [(10, FRONT, True)])
        self.assertIn(EV_BACK, names(ev))

    def test_no_turn_motion_mode_cancels(self):
        """'motion' 모드는 움직임이 없으면 뒷모습을 찍지 않고 시간 초과로 취소"""
        fsm = CaptureFSM(FsmConfig(stable_sec=2.0, mode='motion', turn_timeout_sec=8))
        ev = run(fsm, [(14, FRONT, True)])
        self.assertNotIn(EV_BACK, names(ev))
        self.assertIn(EV_CANCEL, names(ev))

    def test_face_check_blocks_back_when_face_visible(self):
        """'motion_face': 몸을 흔들었다 다시 앞을 보면(얼굴 보임) 뒷모습으로 찍지 않음"""
        fsm = CaptureFSM(FsmConfig(stable_sec=2.0, mode='motion_face', turn_timeout_sec=8))
        ev = run(fsm, [(3, FRONT, True), (1, SIDE, None), (12, FRONT, True)])
        self.assertNotIn(EV_BACK, names(ev))

    def test_face_required_for_front(self):
        """'motion_face': 처음부터 뒤돌아 서 있으면 앞모습으로 찍지 않음"""
        fsm = CaptureFSM(FsmConfig(stable_sec=2.0, mode='motion_face'))
        ev = run(fsm, [(10, BACK, False)])
        self.assertEqual(ev, [])

    def test_out_of_position_not_captured(self):
        """머리·발이 잘리거나 가장자리에 서면 촬영하지 않음"""
        fsm = CaptureFSM(FsmConfig(stable_sec=1.0, mode='stable'))
        self.assertEqual(run(fsm, [(5, (540, 0, 740, 720), True)]), [])
        self.assertEqual(run(fsm, [(5, (20, 60, 220, 690), True)]), [])
        self.assertEqual(run(fsm, [(5, (600, 300, 680, 600), True)]), [])  # 너무 멂

    def test_rearm_after_leaving(self):
        """세트 완료 뒤 자리를 떠났다 돌아오면 다시 촬영 가능"""
        fsm = CaptureFSM(FsmConfig(stable_sec=1.0, mode='motion'))
        ev = run(fsm, [(2, FRONT, True), (1, SIDE, None), (2, BACK, False), (3, None, None),
                       (2, FRONT, True), (1, SIDE, None), (2, BACK, False)])
        self.assertEqual(names(ev).count(EV_BACK), 2)
        self.assertIn(EV_REARM, names(ev))

    def test_stable_sec_controls_timing(self):
        """N 값만큼 기다린 뒤 앞모습 촬영"""
        for n in (1.0, 2.0, 3.0):
            fsm = CaptureFSM(FsmConfig(stable_sec=n, mode='stable'))
            ev = run(fsm, [(5, FRONT, True)])
            self.assertAlmostEqual(ev[0][0], n, delta=0.15)


class GestureModeTest(unittest.TestCase):
    """mode='gesture': 손바닥 신호 -> 2초 대기 -> 손 내리고 멈추면 앞모습, 뒷모습은 motion 과 같음"""

    PALM = (520, 30, 760, 690)   # 손을 들어 박스가 넓어진 상태

    def cfg(self, **kw):
        return FsmConfig(stable_sec=2.0, mode='gesture', **kw)

    def test_palm_then_front_and_back(self):
        fsm = CaptureFSM(self.cfg())
        ev = run(fsm, [(2, FRONT, True), (1, self.PALM, True, 'Open_Palm'), (3, FRONT, True),
                       (1, SIDE, None), (3, BACK, False)])
        self.assertEqual(names(ev), [EV_ARM, 'FRONT', 'PROMPT_TURN', EV_BACK])
        t_arm = ev[0][0]
        t_front = ev[1][0]
        self.assertGreaterEqual(t_front - t_arm, 2.0)   # 신호 후 최소 2초 뒤 촬영

    def test_standing_without_palm_not_captured(self):
        fsm = CaptureFSM(self.cfg())
        ev = run(fsm, [(20, FRONT, True)])
        self.assertEqual(ev, [])
        self.assertEqual(fsm.status.reason, 'wait_palm')

    def test_brief_palm_flash_ignored(self):
        # 0.1초 스친 손바닥(오검출)은 신호로 보지 않음
        fsm = CaptureFSM(self.cfg())
        ev = run(fsm, [(2, FRONT, True), (0.1, FRONT, True, 'Open_Palm'), (10, FRONT, True)])
        self.assertEqual(ev, [])

    def test_other_gesture_ignored(self):
        fsm = CaptureFSM(self.cfg())
        ev = run(fsm, [(2, FRONT, True), (1, self.PALM, True, 'Thumb_Up'), (5, FRONT, True)])
        self.assertEqual(ev, [])

    def test_victory_accepted_when_configured(self):
        fsm = CaptureFSM(self.cfg(gesture_names=('Open_Palm', 'Victory')))
        ev = run(fsm, [(2, FRONT, True), (1, self.PALM, True, 'Victory'), (3, FRONT, True)])
        self.assertEqual(names(ev)[:2], [EV_ARM, 'FRONT'])

    def test_waits_until_hand_fully_lowered(self):
        # 손을 내리는 중(Thumb_Up 등으로 인식)에는 찍지 않고, 손이 안 보인 뒤 0.5초 멈추면 촬영
        fsm = CaptureFSM(self.cfg())
        ev = run(fsm, [(2, FRONT, True), (1, self.PALM, True, 'Open_Palm'), (3, FRONT, True, 'Thumb_Up'),
                       (2, FRONT, True)])
        self.assertEqual(names(ev)[:2], [EV_ARM, 'FRONT'])
        self.assertGreaterEqual(ev[1][0], 6.5)

    def test_hand_kept_up_expires(self):
        # 손을 계속 들고 있으면 앞모습을 찍지 않고 예약이 만료됨
        fsm = CaptureFSM(self.cfg())
        ev = run(fsm, [(2, FRONT, True), (12, FRONT, True, 'Open_Palm')])
        self.assertIn(EV_DISARM, names(ev))
        self.assertNotIn('FRONT', names(ev))

    def test_out_of_position_after_palm_expires(self):
        fsm = CaptureFSM(self.cfg())
        ev = run(fsm, [(2, FRONT, True), (1, self.PALM, True, 'Open_Palm'), (12, None, None)])
        self.assertEqual(names(ev), [EV_ARM, EV_DISARM])


if __name__ == '__main__':
    unittest.main()

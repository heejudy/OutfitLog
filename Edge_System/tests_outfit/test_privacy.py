"""개인정보: 저장 사진의 머리 부분을 타원으로 가리는지 테스트 (얼굴이 LLM·서버로 가지 않음)."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from outfit_capture import crop_person, head_ellipse


class HideHeadTest(unittest.TestCase):

    def setUp(self):
        rng = np.random.default_rng(0)
        self.frame = rng.integers(0, 256, (1280, 720, 3), dtype=np.uint8)   # 세로 화면
        self.frame[:120] = (200, 205, 210)                                  # 위쪽 = 벽(배경)
        self.box = (200, 100, 520, 800)                                     # 사람 박스 (축소 없이 잘리는 크기)
        pad = 0.08
        bw, bh = self.box[2] - self.box[0], self.box[3] - self.box[1]
        self.off = (int(self.box[0] - bw * pad), int(self.box[1] - bh * pad))   # 자른 사진의 원점

    def local_head(self):
        (cx, cy), (rx, ry) = head_ellipse(self.box)
        return int(cx - self.off[0]), int(cy - self.off[1]), int(rx), int(ry)

    def test_face_area_filled_with_background_color(self):
        img = crop_person(self.frame, self.box)
        cx, cy, rx, ry = self.local_head()
        face = img[cy - ry // 2:cy + ry // 2, cx - rx // 2:cx + rx // 2].reshape(-1, 3)
        self.assertEqual(len(np.unique(face, axis=0)), 1)                  # 얼굴 자리는 한 가지 색
        np.testing.assert_allclose(face[0], (200, 205, 210), atol=3)       # 배경과 비슷한 색

    def test_covers_typical_head(self):
        x1, y1, x2, y2 = self.box
        (cx, cy), (rx, ry) = head_ellipse(self.box)
        h = y2 - y1
        self.assertLessEqual(cy - ry, y1)                  # 박스 위끝(머리카락)까지
        self.assertGreaterEqual(cy + ry, y1 + 0.15 * h)    # 턱(전신의 위 ~13%)까지
        self.assertGreaterEqual(rx * 2, 0.15 * h)          # 머리 폭보다 넓게

    def test_body_region_unchanged(self):
        img = crop_person(self.frame, self.box)
        raw = crop_person(self.frame, self.box, hide_face=False)
        _, cy, _, ry = self.local_head()
        np.testing.assert_array_equal(img[cy + ry + 2:], raw[cy + ry + 2:])   # 옷 부분은 그대로 (태그 정확도 영향 없음)

    def test_original_frame_not_modified(self):
        before = self.frame.copy()
        crop_person(self.frame, self.box)
        np.testing.assert_array_equal(self.frame, before)   # 화면 표시·녹화용 원본 프레임은 건드리지 않음


if __name__ == '__main__':
    unittest.main()

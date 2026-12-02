"""F2 태그 검증·재시도 테스트 (실제 API 호출 없이 응답을 흉내냄)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from outfit import tagger
from outfit.vocab import outfit_label, validate

GOOD = '{"top_type": "니트", "top_color": "베이지", "bottom_type": "청바지", "bottom_color": "파랑", "outer_type": "없음", "outer_color": ""}'


class VocabTest(unittest.TestCase):
    def test_valid(self):
        tags, err = validate({"top_type": "니트", "top_color": "베이지", "bottom_type": "청바지",
                              "bottom_color": "파랑", "outer_type": "코트", "outer_color": "검정"})
        self.assertIsNone(err)
        self.assertEqual(tags['outer_color'], '검정')

    def test_out_of_vocab_rejected(self):
        _, err = validate({"top_type": "데님셔츠", "top_color": "파랑", "bottom_type": "청바지",
                           "bottom_color": "파랑", "outer_type": "없음", "outer_color": ""})
        self.assertIn('top_type', err)

    def test_hidden_top_clears_color_and_label(self):
        tags, err = validate({"top_type": "확인불가", "top_color": "기타", "bottom_type": "청바지",
                              "bottom_color": "파랑", "outer_type": "점퍼", "outer_color": "검정"})
        self.assertIsNone(err)
        self.assertEqual(tags["top_color"], "")
        self.assertEqual(outfit_label(tags), "파랑 청바지 + 검정 점퍼")
        _, err = validate({"top_type": "니트", "top_color": "", "bottom_type": "청바지",
                           "bottom_color": "파랑", "outer_type": "없음", "outer_color": ""})
        self.assertIn("top_color", err)                     # 상의가 보이면 색은 필수

    def test_outer_none_clears_color(self):
        tags, err = validate({"top_type": "니트", "top_color": "베이지", "bottom_type": "청바지",
                              "bottom_color": "파랑", "outer_type": "없음", "outer_color": "검정"})
        self.assertEqual(tags['outer_color'], '')


class TaggerRetryTest(unittest.TestCase):
    def setUp(self):
        os.environ['LLM_PROVIDER'] = 'gemini'

    def tearDown(self):
        os.environ.pop('LLM_PROVIDER', None)

    def test_retry_after_format_error(self):
        replies = iter([('네, 분석 결과입니다', 'm'), ('```json\n' + GOOD + '\n```', 'm')])
        with mock.patch.object(tagger, '_call_gemini', side_effect=lambda *a, **k: next(replies)):
            res = tagger.tag_outfit('f.jpg', 'b.jpg')
        self.assertEqual(res['status'], 'ok')
        self.assertEqual(len(res['raw']['attempts']), 2)
        self.assertEqual(res['tags']['bottom_type'], '청바지')

    def test_fail_after_max_attempts(self):
        bad = GOOD.replace('니트', '스웨터')
        with mock.patch.object(tagger, '_call_gemini', return_value=(bad, 'm')):
            res = tagger.tag_outfit('f.jpg', 'b.jpg')
        self.assertEqual(res['status'], 'failed')
        self.assertEqual(len(res['raw']['attempts']), tagger.MAX_ATTEMPTS)

    def test_busy_server_switches_model(self):
        # 503(혼잡)이면 같은 질문을 다음 모델로 보내고, 성공하면 그 결과 사용
        import requests
        err = requests.HTTPError(response=mock.Mock(status_code=503))
        good = GOOD
        calls = []

        def fake(images, extra='', model=None):
            calls.append(model)
            if len(calls) == 1:
                raise err
            return good, model
        with mock.patch.dict(os.environ, {'GEMINI_API_KEY': 'x', 'GEMINI_MODEL': 'a,b', 'LLM_PROVIDER': 'gemini'}), \
                mock.patch.object(tagger, '_call_gemini', side_effect=fake), \
                mock.patch.object(tagger, 'BACKOFF_SCALE', 0):
            res = tagger.tag_outfit('f.jpg', 'b.jpg')
        self.assertEqual(res['status'], 'ok')
        self.assertEqual(calls, ['a', 'b'])

    def test_no_key_fails_gracefully(self):
        os.environ['LLM_PROVIDER'] = 'none'
        res = tagger.tag_outfit('f.jpg', 'b.jpg')
        self.assertEqual(res['status'], 'failed')


if __name__ == '__main__':
    unittest.main()

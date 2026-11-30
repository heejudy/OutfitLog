"""앞·뒤 사진 + 태그 세트를 REST API 로 게시 (요구조건 1-4).

공통과제2 changedetection.py 의 '오프라인 재전송 큐 + uid 중복 방지'를 그대로 가져와
이미지 1장 -> 세트(앞·뒤 2장 + 태그) 단위로 바꿨다.
  - edge_queue/<시각>_<uid>/ 폴더에 front.jpg, back.jpg, meta.json 저장
  - 백그라운드 스레드가 오래된 순서로 POST /api_root/Post/ (Token 인증)
  - 서버가 꺼져 있으면 보관 후 RETRY_INTERVAL 초마다 재시도, 재시작해도 유실 없음

환경변수: PHOTOBLOG_HOST, PHOTOBLOG_USERNAME, PHOTOBLOG_PASSWORD (또는 PHOTOBLOG_TOKEN)
"""
import json
import os
import pathlib
import shutil
import threading
import time

import requests


class OutfitUploader:
    RETRY_INTERVAL = 10
    TIMEOUT = 15

    def __init__(self, queue_dir):
        self.HOST = os.environ.get('PHOTOBLOG_HOST', 'http://127.0.0.1:8000').rstrip('/')
        self.username = os.environ.get('PHOTOBLOG_USERNAME', '')
        self.password = os.environ.get('PHOTOBLOG_PASSWORD', '')
        self.token = os.environ.get('PHOTOBLOG_TOKEN', '')
        self.queue_dir = pathlib.Path(queue_dir)
        self.queue_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._wakeup = threading.Event()
        self._online = None
        if not self.token:
            self._fetch_token()
        print(f'[Uploader] HOST={self.HOST}, token={"OK" if self.token else "없음(오프라인)"}, 대기 {self.pending_count()}건')
        threading.Thread(target=self._worker_loop, name='OutfitUploader', daemon=True).start()
        self._wakeup.set()

    def _fetch_token(self):
        if not (self.username and self.password):
            print('[Uploader] PHOTOBLOG_USERNAME/PASSWORD(또는 PHOTOBLOG_TOKEN) 환경변수가 없습니다.')
            return False
        try:
            res = requests.post(self.HOST + '/api-token-auth/',
                                {'username': self.username, 'password': self.password}, timeout=self.TIMEOUT)
            res.raise_for_status()
            self.token = res.json()['token']
            return True
        except requests.RequestException as e:
            if self._online is not False:
                print(f'[Uploader] 토큰 발급 실패 -> 오프라인 모드: {e.__class__.__name__}')
            return False

    # ------------------------------------------------------------ 큐 등록
    def enqueue(self, item_id, front_path, back_path, meta):
        item = self.queue_dir / item_id
        item.mkdir(parents=True, exist_ok=True)
        shutil.copy(front_path, item / 'front.jpg')
        shutil.copy(back_path, item / 'back.jpg')
        (item / 'meta.json').write_text(json.dumps(meta, ensure_ascii=False), encoding='utf-8')
        print(f'[Uploader] 전송 대기열 등록: {meta["title"]} (대기 {self.pending_count()}건)')
        self._wakeup.set()

    def pending_count(self):
        return len([p for p in self.queue_dir.iterdir() if (p / 'meta.json').exists()])

    # ---------------------------------------------------------------- 전송
    def _post_item(self, item):
        meta = json.loads((item / 'meta.json').read_text(encoding='utf-8'))
        headers = {'Authorization': 'Token ' + self.token, 'Accept': 'application/json'}
        data = {k: v for k, v in meta.items() if k != 'tag_raw'}
        data['tag_raw'] = json.dumps(meta.get('tag_raw'), ensure_ascii=False)
        with open(item / 'front.jpg', 'rb') as f1, open(item / 'back.jpg', 'rb') as f2:
            files = {'image': ('front.jpg', f1, 'image/jpeg'), 'image_back': ('back.jpg', f2, 'image/jpeg')}
            res = requests.post(self.HOST + '/api_root/Post/', data=data, files=files,
                                headers=headers, timeout=self.TIMEOUT)
        if res.status_code in (200, 201):   # 201 신규, 200 이미 등록된 uid
            print(f'[Uploader] 게시 완료 ({res.status_code}) id={res.json().get("id")} {meta["title"]}')
            shutil.rmtree(item, ignore_errors=True)
            return True
        if res.status_code == 401:
            self.token = ''
        elif res.status_code == 400:
            failed = self.queue_dir.parent / 'edge_queue_failed'
            failed.mkdir(exist_ok=True)
            shutil.move(str(item), str(failed / item.name))
            print(f'[Uploader] 400 응답 -> edge_queue_failed/ 로 이동: {res.text[:300]}')
        else:
            print(f'[Uploader] 응답 {res.status_code}: {res.text[:200]}')
        return False

    def flush(self):
        sent = 0
        with self._lock:
            for item in sorted(p for p in self.queue_dir.iterdir() if (p / 'meta.json').exists()):
                if not self.token and not self._fetch_token():
                    self._set_online(False)
                    break
                try:
                    if self._post_item(item):
                        sent += 1
                        self._set_online(True)
                except requests.RequestException as e:
                    self._set_online(False, e)
                    break
        return sent

    def _set_online(self, online, err=None):
        if online != self._online:
            if online:
                print('[Uploader] 서버 연결됨')
            else:
                print(f'[Uploader] 서버 연결 실패{f" ({err.__class__.__name__})" if err else ""} '
                      f'- 대기열에 보관, {self.RETRY_INTERVAL}초 후 재시도')
            self._online = online

    def _worker_loop(self):
        while True:
            self._wakeup.wait(timeout=self.RETRY_INTERVAL)
            self._wakeup.clear()
            if self.pending_count():
                self.flush()

    def wait_until_flushed(self, timeout=30):
        deadline = time.time() + timeout
        while self.pending_count() and time.time() < deadline:
            self._wakeup.set()
            time.sleep(0.5)
        return self.pending_count() == 0

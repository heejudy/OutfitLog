# Outfit Log — 착장 기록 서비스 (FinalTerm, 2023105649)

노트북 카메라 앞에서 **앞을 보고 멈춘 뒤 뒤돌아 다시 멈추면** 앞·뒤 착장 사진이 자동 촬영되고,
Vision LLM 이 옷 종류·색상 태그를 붙여 블로그(Django)에 게시합니다. Android 앱에서 날짜·태그로
지난 코디를 찾고, 최근 7일 안에 같은 조합을 입었으면 **"유사 코디 최근 착용"** 을 표시합니다.

```
Edge_System/    YOLOv5 + 앞·뒤 자동 촬영(F1) + 옷 태그(F2) + REST 게시     (Python)
Service_System/ Django 이미지 블로그 + REST API(목록·검색·유사 코디)       (PythonAnywhere)
Client_System/  Android Native App (Java) - 착장 목록·검색·상세             (Android Studio)
```

| 자유 기능 | 해결하는 문제 | 위치 |
|---|---|---|
| F1 앞·뒤 자동 촬영 | 서 있기만 해도 반복 게시 / 앞·뒤를 따로 찍기 번거로움 | `Edge_System/outfit/capture_fsm.py`, `outfit_capture.py` |
| F2 Vision LLM 옷 태그 | COCO 에 옷 클래스가 없어 무엇을 입었는지 기록 불가 | `Edge_System/outfit/tagger.py`, `vocab.py`, `Service_System/blog/models.py` |
| F3 코디 조회·유사 코디 | 사진만 쌓이면 지난 코디를 찾거나 비교하기 어려움 | `Service_System/blog/filters.py`, `models.py(similar_recent)`, `Client_System/.../MainActivity.java`, `DetailActivity.java` |

## 환경변수 (값은 저장소에 올리지 않음)

| 이름 | 사용처 | 설명 |
|---|---|---|
| `PHOTOBLOG_HOST` | Edge | 서버 주소 (예: `https://heeju1223.pythonanywhere.com`) |
| `PHOTOBLOG_USERNAME`, `PHOTOBLOG_PASSWORD` | Edge | 토큰 발급용 계정 (또는 `PHOTOBLOG_TOKEN`) |
| `GEMINI_API_KEY` 또는 `OPENAI_API_KEY` | Edge | Vision LLM 키 (둘 중 하나) |
| `LLM_PROVIDER` | Edge | `gemini` / `openai` / `none` (생략 시 키가 있는 쪽) |
| `GEMINI_MODEL`, `OPENAI_MODEL` | Edge | 선택, 기본 `gemini-3.5-flash-lite,gemini-3.1-flash-lite`(혼잡 시 다음 모델) / `gpt-4o-mini` |
| `STUDENT_TAG` | Edge | 게시글 제목 표기, 기본 `5649` |
| `OUTFIT_PRIVATE_DIR` | Edge | 실험 녹화 저장 폴더, 기본 `~/Desktop/OutfitLog_private` (저장소 밖) |
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG` | Service | 배포 시 비밀키 설정, `DJANGO_DEBUG=0` |
| `SIMILAR_DAYS` | Service | 유사 코디 판정 기간, 기본 7 |
| `DJANGO_API_TOKEN`, `SERVER_URL` | Client | `~/.gradle/gradle.properties` 에 작성 (저장소 밖) |

Edge 는 `Edge_System/.env.example` 을 `.env` 로 복사해 채운 뒤 `set -a; source .env; set +a` 로 불러옵니다.

## 실행

### Service (로컬)
```bash
cd Service_System
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
python manage.py test blog        # 테스트 28개
```

### Edge
```bash
cd Edge_System
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
# 손 제스처 모델 (MediaPipe 공식 배포, 약 8MB)
curl -L -o weights/gesture_recognizer.task https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/latest/gesture_recognizer.task
set -a; source .env; set +a
python outfit_capture.py                              # 노트북 카메라, N=2초, motion_face
python outfit_capture.py --stable-sec 3 --mode motion # 값 바꿔 실행
python outfit_capture.py --mode gesture               # 손바닥을 보이면 2초 뒤 앞모습 촬영
python -m unittest discover -s tests_outfit           # 테스트 30개
```
- `--mode gesture`: 손바닥(Open_Palm)을 0.3초 이상 보이면 촬영 예약 → 2초 동안 손을 내리고 자세 잡기 → 0.5초 멈추면 앞모습.
  뒷모습은 손을 보여줄 수 없으므로 다른 모드처럼 "움직임 후 N초 정지"로 찍습니다. `--gesture Open_Palm,Victory` 로 브이도 허용.
- 제스처 모델이 있으면 다른 모드로 실행해도 프레임마다 손 제스처가 로그에 기록되어, 같은 녹화로 gesture 모드까지 비교할 수 있습니다.
- 개인정보: 저장되는 앞·뒤 사진은 **머리 부분을 배경색 타원으로 가린** 것만 남습니다. 그래서 Vision LLM·서버·앱 어디에도 얼굴이 가지 않습니다. 끄려면 `--keep-face`.
- 노트북을 세로로 세워 쓰면 `--rotate cw` (화면이 거꾸로면 `ccw`).
- 화면 창에서 `q` 로 종료. 촬영 세트는 `captures/<시각>_<id>/front.jpg, back.jpg, tags.json` 에 저장되고 서버로 게시됩니다.
- 서버가 꺼져 있으면 `edge_queue/` 에 보관 후 자동 재전송합니다.

### Client
Android Studio 로 `Client_System` 열기 → `~/.gradle/gradle.properties` 에 아래 작성 → Run.
```
DJANGO_API_TOKEN=<서버에서 발급한 토큰>
# 로컬 서버로 테스트할 때만: SERVER_URL=http://10.0.2.2:8000
```

## 실험 (교수님 피드백 반영)

### 1) 정지 시간 N·뒤돌기 판정 값을 정한 근거 — `experiments/sweep_fsm.py`
1. 시나리오별로 녹화하면서 실행합니다. 프레임마다 YOLO 박스·얼굴 검출 결과가 `experiments/logs/*.csv` 로 남습니다.
   ```bash
   python outfit_capture.py --label normal1 --record normal1.mp4 --no-upload --no-tag
   ```
   녹화 영상은 개인정보이므로 저장소 밖 `~/Desktop/OutfitLog_private/` 에만 저장됩니다 (`OUTFIT_PRIVATE_DIR` 로 변경 가능).
   저장소에는 숫자만 담긴 관측 로그(CSV)와 결과표만 올립니다.
   권장 시나리오: 정상(앞→뒤) 5회, 화면 앞 지나가기 3회, 뒤돌지 않고 서 있기(폰 보기) 3회, 처음부터 뒤돌아 서기 2회
   정상 시나리오에서는 시작할 때 손바닥을 한 번 보여 주면 gesture 모드도 같은 녹화로 비교됩니다.
2. `experiments/scenarios.csv` 에 로그 파일과 기대 세트 수를 적습니다 (`experiments/scenarios.example.csv` 참고).
3. 같은 로그로 N=0.5~3초 × 판정 모드 4개(`stable` / `motion` / `motion_face` / `gesture`)를 다시 돌려 비교합니다.
   ```bash
   python experiments/sweep_fsm.py      # -> experiments/results/fsm_sweep.md
   ```

### 2) 옷 태그 정확도 — `experiments/eval_tags.py`
```bash
python experiments/eval_tags.py --init     # experiments/tag_truth.csv 생성 -> 실제 옷을 직접 기입
python experiments/eval_tags.py            # -> experiments/results/tag_eval.md (항목별 정확도)
```

### 3) 적용 전 측정 (ch08 기본 시스템)
```bash
cd Edge_System
python detect.py --source 0 --classes 0    # 기존 changedetection.py 로 게시, 서 있는 동안 게시물 수 측정
```

## 배포 (PythonAnywhere)
```bash
git clone https://github.com/heejudy/OutfitLog.git
cd OutfitLog/Service_System
mkvirtualenv outfitlog --python=python3.13 && pip install -r requirements.txt
python manage.py migrate && python manage.py createsuperuser && python manage.py collectstatic
python manage.py create_viewer viewer   # 보기 전용 계정 (비밀번호를 물어봄)
```
- 블로그 화면은 **로그인한 사람만** 볼 수 있습니다 (`/accounts/login/`). 글 쓰기·고치기는 관리자만 가능합니다.
- 교수님 확인용으로 `viewer` 같은 보기 전용 계정을 만들고, 아이디·비밀번호는 **보고서·제출 양식에만** 적습니다 (저장소에 올리지 않음).
  이 계정은 목록·상세만 볼 수 있고 글 작성·수정, 관리자 페이지, REST API 는 쓸 수 없습니다.
  비밀번호 변경: `python manage.py create_viewer viewer --reset`
- 사진 파일(`/media/...`)도 웹은 로그인, Android 앱은 토큰이 있어야 받을 수 있습니다. 없으면 404.
- Edge 게시와 Android 앱은 관리자 계정의 토큰을 그대로 사용합니다.
Web 탭: Source `~/OutfitLog/Service_System`, WSGI 에 `mysite.settings`, Static 은 `/static/` → `staticfiles` **하나만** (`/media/` 는 넣지 않음: 사진은 Django 가 로그인·토큰 확인 후 보냄),
Environment 에 `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0` 설정.

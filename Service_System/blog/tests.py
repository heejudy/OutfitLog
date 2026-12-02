# from django.test import TestCase

# # Create your tests here.

from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase


class PostAPITest(APITestCase):

    def setUp(self):
        User = get_user_model()

        self.admin_user = User.objects.create_superuser(
            username="testadmin",
            email="test@example.com",
            password="TestPassword123!"
        )

        self.token = Token.objects.create(user=self.admin_user)
        self.url = "/api_root/Post/"

    def test_get_without_authentication(self):
        """인증 없이 GET 요청 시 접근 차단"""
        response = self.client.get(self.url)

        self.assertIn(response.status_code, [401, 403])

    def test_get_with_token(self):
        """관리자 토큰으로 GET 요청 시 성공"""
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Token {self.token.key}"
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.data, list)

    def test_post_without_authentication(self):
        """인증 없이 POST 요청 시 접근 차단"""
        response = self.client.post(
            self.url,
            {
                "title": "자동 테스트 게시물",
                "text": "API 테스트"
            },
            format="json"
        )

        self.assertIn(response.status_code, [401, 403])

# ---------------------------------------------------------------------------
# 공통평가 02 - YOLO 엣지 클라이언트 업로드 / 편의 기능 2(중복 방지) 테스트
# ---------------------------------------------------------------------------
import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from blog.models import Post

TEMP_MEDIA = tempfile.mkdtemp()


def make_jpeg(name="detected.jpg"):
    buf = io.BytesIO()
    Image.new("RGB", (320, 240), (200, 50, 50)).save(buf, format="JPEG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class EdgeUploadAPITest(APITestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        User = get_user_model()
        self.admin_user = User.objects.create_superuser(
            username="edge", email="edge@example.com", password="EdgePassword123!"
        )
        self.url = "/api_root/Post/"

    def login_with_token_api(self):
        """changedetection.py 와 동일하게 /api-token-auth/ 로 토큰 발급"""
        res = self.client.post(
            "/api-token-auth/",
            {"username": "edge", "password": "EdgePassword123!"},
        )
        self.assertEqual(res.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + res.data["token"])

    def edge_payload(self, uid="a1b2c3"):
        return {
            "uid": uid,
            "title": "person",
            "text": "person, ",
            "created_date": "2026-11-09T10:00:00+09:00",
            "published_date": "2026-11-09T10:00:00+09:00",
            "image": make_jpeg(),
        }

    def test_edge_upload_creates_post(self):
        """토큰 인증 후 검출 이미지 업로드 -> 201, 작성자는 토큰 사용자"""
        self.login_with_token_api()
        res = self.client.post(self.url, self.edge_payload(), format="multipart")
        self.assertEqual(res.status_code, 201)
        post = Post.objects.get(uid="a1b2c3")
        self.assertEqual(post.author, self.admin_user)
        self.assertEqual(post.title, "person")
        self.assertTrue(post.image.name.endswith(".jpg"))

    def test_jwt_prefix_is_rejected(self):
        """강의 코드의 'JWT <token>' 헤더는 TokenAuthentication 에서 인증되지 않음"""
        token = Token.objects.create(user=self.admin_user)
        self.client.credentials(HTTP_AUTHORIZATION="JWT " + token.key)
        res = self.client.post(self.url, self.edge_payload(), format="multipart")
        self.assertIn(res.status_code, [401, 403])

    def test_duplicate_uid_is_not_created_twice(self):
        """편의 기능 2: 같은 uid 재전송 시 200 + 기존 게시물 반환 (중복 생성 X)"""
        self.login_with_token_api()
        first = self.client.post(self.url, self.edge_payload("dup-1"), format="multipart")
        second = self.client.post(self.url, self.edge_payload("dup-1"), format="multipart")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.data["id"], first.data["id"])
        self.assertEqual(Post.objects.filter(uid="dup-1").count(), 1)

    def test_detection_time_is_preserved(self):
        """오프라인 후 늦게 전송돼도 실제 검출 시각(created_date)이 유지됨"""
        self.login_with_token_api()
        res = self.client.post(self.url, self.edge_payload("late-1"), format="multipart")
        self.assertEqual(res.status_code, 201)
        self.assertTrue(res.data["created_date"].startswith("2026-11-09T10:00:00"))

    def test_list_returns_latest_first(self):
        """목록 API 는 최신 검출 순으로 반환"""
        self.login_with_token_api()
        old = self.edge_payload("old")
        old["created_date"] = "2026-11-01T09:00:00+09:00"
        self.client.post(self.url, old, format="multipart")
        self.client.post(self.url, self.edge_payload("new"), format="multipart")
        res = self.client.get(self.url)
        self.assertEqual([p["uid"] for p in res.data][:2], ["new", "old"])


# ---------------------------------------------------------------------------
# FinalTerm - F1(앞·뒤 세트) / F2(태그 저장) / F3(날짜·태그 검색, 유사 코디)
# ---------------------------------------------------------------------------
from datetime import timedelta

from django.utils import timezone


@override_settings(MEDIA_ROOT=TEMP_MEDIA, SIMILAR_DAYS=7)
class OutfitAPITest(APITestCase):

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_superuser(username="edge5649", email="e@example.com", password="EdgePassword123!")
        self.client.credentials(HTTP_AUTHORIZATION="Token " + Token.objects.create(user=self.user).key)
        self.url = "/api_root/Post/"

    def outfit(self, uid, when, top=("니트", "베이지"), bottom=("청바지", "파랑"), status="ok", outer=("없음", "")):
        data = {
            "uid": uid, "title": f"{when[:10]} 착장 (5649)", "text": "",
            "created_date": when, "published_date": when,
            "image": make_jpeg("front.jpg"), "image_back": make_jpeg("back.jpg"),
            "top_type": top[0], "top_color": top[1], "bottom_type": bottom[0], "bottom_color": bottom[1],
            "outer_type": outer[0], "outer_color": outer[1], "tag_status": status,
        }
        res = self.client.post(self.url, data, format="multipart")
        self.assertEqual(res.status_code, 201, res.data)
        return res.data

    def test_front_back_and_tags_saved(self):
        """F1/F2: 앞·뒤 사진 2장과 태그가 게시물 1건으로 저장"""
        data = self.outfit("set-1", "2026-12-01T08:00:00+09:00")
        self.assertTrue(data["image"].endswith(".jpg"))
        self.assertTrue(data["image_back"].endswith(".jpg"))
        self.assertEqual(data["tags"], ["니트", "베이지", "청바지", "파랑"])
        self.assertEqual(data["outfit_label"], "베이지 니트 + 파랑 청바지")
        self.assertEqual(Post.objects.count(), 1)

    def test_hidden_top_under_outer_not_shown(self):
        """F2: 아우터에 가려 상의가 '확인불가'면 상의·그 색은 표시하지 않음 (예전 '기타' 값도)"""
        data = self.outfit("set-h", "2026-12-02T08:00:00+09:00", top=("확인불가", "기타"), outer=("점퍼", "검정"))
        self.assertEqual(data["tags"], ["청바지", "파랑", "점퍼", "검정"])
        self.assertEqual(data["outfit_label"], "파랑 청바지 + 검정 점퍼")

    def test_hidden_top_without_outer_still_shown(self):
        """아우터도 없는데 상의를 못 봤으면 '확인불가'를 그대로 보여 줌 (색은 빼고)"""
        data = self.outfit("set-n", "2026-12-02T08:00:00+09:00", top=("확인불가", ""))
        self.assertEqual(data["outfit_label"], "확인불가 + 파랑 청바지")

    def test_filter_by_tag_and_date(self):
        """F3: 태그 검색(여러 단어 AND)과 날짜 검색"""
        self.outfit("a", "2026-12-01T08:00:00+09:00")
        self.outfit("b", "2026-12-02T08:00:00+09:00", top=("셔츠", "흰색"), bottom=("슬랙스", "검정"))
        self.assertEqual(len(self.client.get(self.url, {"tag": "청바지"}).data), 1)
        self.assertEqual(len(self.client.get(self.url, {"tag": "#셔츠 검정"}).data), 1)
        self.assertEqual(len(self.client.get(self.url, {"tag": "셔츠 파랑"}).data), 0)
        res = self.client.get(self.url, {"date": "2026-12-02"})
        self.assertEqual([p["uid"] for p in res.data], ["b"])
        self.assertEqual(len(self.client.get(self.url, {"date": "잘못된값"}).data), 0)

    def test_similar_recent_within_days(self):
        """F3: 7일 이내 같은 상·하의 종류·색상 -> 유사 코디, 8일 전·다른 색은 제외"""
        now = timezone.localtime()
        iso = lambda d: (now - timedelta(days=d)).isoformat()
        old = self.outfit("old", iso(8))           # 기간 밖
        mid = self.outfit("mid", iso(3))           # 기간 안, 같은 조합
        self.outfit("diff", iso(2), top=("니트", "회색"))  # 색이 다름
        today = self.outfit("today", iso(0))
        self.assertEqual([s["id"] for s in today["similar_recent"]], [mid["id"]])
        self.assertTrue(today["similar_recent"][0]["created_date"].endswith("+09:00"))  # 한국 시간으로 응답
        res = self.client.get(f"{self.url}{today['id']}/similar/")
        self.assertTrue(res.data["similar_recent"])
        self.assertEqual(res.data["days"], 7)
        # 가장 오래된 기록은 그 이전 기록이 없으므로 유사 코디 없음
        self.assertEqual(self.client.get(f"{self.url}{old['id']}/").data["similar_recent"], [])

    def test_failed_tag_post_is_still_saved_but_not_similar(self):
        """F2: 태그 실패여도 사진은 게시되고, 유사 코디 비교에서는 제외"""
        self.outfit("x1", "2026-12-01T08:00:00+09:00")
        data = self.outfit("x2", "2026-12-02T08:00:00+09:00", top=("", ""), bottom=("", ""), status="failed")
        self.assertEqual(data["tag_status"], "failed")
        self.assertEqual(data["similar_recent"], [])

    def test_tag_list_api(self):
        self.outfit("t1", "2026-12-01T08:00:00+09:00")
        self.outfit("t2", "2026-12-02T08:00:00+09:00", top=("셔츠", "흰색"))
        res = self.client.get(self.url + "tags/")
        self.assertEqual(res.data[0], {"tag": "청바지", "count": 2})

    def test_web_list_search(self):
        """웹 블로그 목록에서도 태그 검색 동작"""
        self.outfit("w1", "2026-11-01T08:00:00+09:00")  # 게시 시각이 지난 기록만 웹에 노출
        self.client.force_login(self.user)  # 웹 화면은 로그인 필요
        res = self.client.get("/", {"tag": "청바지"})
        self.assertContains(res, "#청바지")
        self.assertContains(res, "검색 결과 1건")

    def test_tag_raw_string_is_parsed(self):
        """엣지는 multipart 로 tag_raw 를 JSON 문자열로 보냄 -> 객체로 저장·응답"""
        data = {"uid": "raw-1", "title": "t", "image": make_jpeg(), "image_back": make_jpeg(),
                "tag_status": "failed", "tag_raw": '{"provider": "none", "attempts": []}'}
        res = self.client.post(self.url, data, format="multipart")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["tag_raw"]["provider"], "none")


# ---------------------------------------------------------------------------
# 배포: 블로그 화면은 로그인 필요, 보기 전용 계정(교수님 확인용)은 읽기만
# ---------------------------------------------------------------------------
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class WebAccessTest(TestCase):

    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser(username="owner", email="o@example.com", password="OwnerPassword123!")
        call_command("create_viewer", "viewer", password="ViewerPassword123!")
        self.viewer = User.objects.get(username="viewer")
        self.post = Post.objects.create(author=self.admin, title="착장", text="", image=make_jpeg(),
                                        published_date=timezone.now() - timedelta(minutes=1))

    def test_anonymous_redirected_to_login(self):
        """로그인 안 하면 목록·상세·글쓰기 모두 로그인 페이지로"""
        for url in ["/", f"/post/{self.post.pk}/", "/post/new/", f"/post/{self.post.pk}/edit/"]:
            res = self.client.get(url)
            self.assertEqual(res.status_code, 302, url)
            self.assertTrue(res["Location"].startswith("/accounts/login/"), url)

    def test_login_page_and_login(self):
        self.assertContains(self.client.get("/accounts/login/"), "로그인")
        res = self.client.post("/accounts/login/", {"username": "viewer", "password": "ViewerPassword123!"})
        self.assertRedirects(res, "/")

    def test_viewer_can_read_but_not_write(self):
        """보기 전용 계정: 목록·상세는 200, 글쓰기·고치기는 403, + 버튼 안 보임"""
        self.client.force_login(self.viewer)
        res = self.client.get("/")
        self.assertContains(res, "착장")
        self.assertNotContains(res, 'href="/post/new/"')
        self.assertEqual(self.client.get(f"/post/{self.post.pk}/").status_code, 200)
        self.assertEqual(self.client.get("/post/new/").status_code, 403)
        self.assertEqual(self.client.post(f"/post/{self.post.pk}/edit/", {"title": "바꿈", "text": ""}).status_code, 403)
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, "착장")

    def test_viewer_cannot_use_api_or_admin(self):
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get("/api_root/Post/").status_code, 403)
        self.assertEqual(self.client.get("/admin/").status_code, 302)  # 관리자 로그인으로 돌려보냄

    def test_admin_can_write(self):
        self.client.force_login(self.admin)
        res = self.client.get("/")
        self.assertContains(res, 'href="/post/new/"')
        self.assertEqual(self.client.get("/post/new/").status_code, 200)

    def test_logout(self):
        self.client.force_login(self.viewer)
        res = self.client.post("/accounts/logout/")
        self.assertRedirects(res, "/accounts/login/")
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_create_viewer_rules(self):
        """이미 있으면 --reset 필요, 관리자 계정은 보기 전용으로 못 바꿈, 약한 비밀번호 거절"""
        self.assertFalse(self.viewer.is_staff)
        with self.assertRaises(CommandError):
            call_command("create_viewer", "viewer", password="Another123!pw")
        call_command("create_viewer", "viewer", "--reset", password="Another123!pw")
        self.assertTrue(self.client.login(username="viewer", password="Another123!pw"))
        with self.assertRaises(CommandError):
            call_command("create_viewer", "owner", "--reset", password="Another123!pw")
        with self.assertRaises(CommandError):
            call_command("create_viewer", "weak", password="1234")

    # --- 사진 파일(/media/)도 로그인·토큰 확인 ---
    def media_url(self):
        return self.post.image.url  # /media/images/YYYY/MM/DD/...jpg

    def test_media_hidden_from_anonymous(self):
        self.assertEqual(self.client.get(self.media_url()).status_code, 404)

    def test_media_for_logged_in_viewer(self):
        self.client.force_login(self.viewer)
        res = self.client.get(self.media_url())
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "image/jpeg")
        self.assertIn("private", res["Cache-Control"])

    def test_media_with_app_token(self):
        """Android 앱: 'Authorization: Token ...' 헤더로 사진 받기, 틀린 토큰은 404"""
        token = Token.objects.create(user=self.admin)
        res = self.client.get(self.media_url(), HTTP_AUTHORIZATION="Token " + token.key)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.client.get(self.media_url(), HTTP_AUTHORIZATION="Token wrong").status_code, 404)

    def test_media_path_traversal_blocked(self):
        self.client.force_login(self.admin)
        """media 폴더 밖 파일(settings.py 등)은 관리자라도 못 받음 (Django 가 400/404 로 막음)"""
        for url in ["/media/../mysite/settings.py", "/media/%2e%2e/mysite/settings.py"]:
            res = self.client.get(url)
            self.assertIn(res.status_code, [400, 404], url)
            self.assertNotIn(b"SECRET_KEY", b"".join(getattr(res, "streaming_content", [res.content])))

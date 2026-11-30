from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class Post(models.Model):
    """착장 기록 1건 = 게시물 1건.

    공통과제2 의 Post(제목/본문/이미지/uid)를 그대로 유지하고,
    F1(앞·뒤 한 세트), F2(옷 태그) 를 위한 필드를 추가했다.
      - image      : 앞모습 (기존 필드 재사용 -> 기존 목록 API/블로그 화면과 호환)
      - image_back : 뒷모습 (F1 신규)
      - top_* / bottom_* / outer_* : Vision LLM 이 만든 옷 태그 (F2 신규)
    """

    TAG_PENDING = 'pending'
    TAG_OK = 'ok'
    TAG_FAILED = 'failed'
    TAG_STATUS_CHOICES = [
        (TAG_PENDING, '태그 대기'),
        (TAG_OK, '태그 완료'),
        (TAG_FAILED, '태그 실패'),
    ]

    author = models.ForeignKey('auth.User', on_delete=models.CASCADE)
    title = models.CharField(max_length=200)
    text = models.TextField(blank=True)
    created_date = models.DateTimeField(default=timezone.now)
    published_date = models.DateTimeField(blank=True, null=True)
    image = models.ImageField(upload_to='images/%Y/%m/%d/', default='images/default_error.png')
    # 엣지가 부여한 촬영 건 고유 ID (재전송 시 중복 게시 방지, 공통과제2 편의 기능)
    uid = models.CharField(max_length=64, unique=True, null=True, blank=True)

    # ---- F1: 앞·뒤 한 세트 ----
    image_back = models.ImageField(upload_to='images/%Y/%m/%d/', null=True, blank=True)

    # ---- F2: 옷 태그 (어휘는 Edge_System/outfit/vocab.py 에 고정) ----
    top_type = models.CharField(max_length=20, blank=True)
    top_color = models.CharField(max_length=20, blank=True)
    bottom_type = models.CharField(max_length=20, blank=True)
    bottom_color = models.CharField(max_length=20, blank=True)
    outer_type = models.CharField(max_length=20, blank=True)
    outer_color = models.CharField(max_length=20, blank=True)
    tag_status = models.CharField(max_length=10, choices=TAG_STATUS_CHOICES, default=TAG_PENDING)
    tag_raw = models.JSONField(null=True, blank=True)  # LLM 원본 응답 (검증·디버깅용)

    class Meta:
        ordering = ['-created_date']

    def publish(self):
        self.published_date = timezone.now()
        self.save()

    def __str__(self):
        return self.title

    # ------------------------------------------------------------------ F2
    @property
    def tags(self):
        """검색·표시용 태그 목록. 예) ['니트', '베이지', '청바지', '파랑']"""
        values = [self.top_type, self.top_color, self.bottom_type, self.bottom_color]
        if self.outer_type and self.outer_type != '없음':
            values += [self.outer_type, self.outer_color]
        result = []
        for v in values:
            if v and v not in result:
                result.append(v)
        return result

    @property
    def outfit_label(self):
        """사람이 읽는 요약. 예) '베이지 니트 + 파랑 청바지'"""
        if self.tag_status != self.TAG_OK:
            return ''
        parts = [f'{self.top_color} {self.top_type}'.strip(), f'{self.bottom_color} {self.bottom_type}'.strip()]
        if self.outer_type and self.outer_type != '없음':
            parts.append(f'{self.outer_color} {self.outer_type}'.strip())
        return ' + '.join(p for p in parts if p)

    # ------------------------------------------------------------------ F3
    def similar_recent(self, days=None):
        """이 기록 이전 N일 안에 상·하의 종류와 색상이 모두 같은 기록 (자기 자신 제외).

        개별 옷을 식별하지 않고 태그 4개(상의 종류·색상, 하의 종류·색상)가
        같으면 '유사 코디'로 본다. 아우터는 날씨에 따라 바뀌므로 비교에서 제외.
        """
        if self.tag_status != self.TAG_OK:
            return Post.objects.none()
        days = days or settings.SIMILAR_DAYS
        start = self.created_date - timedelta(days=days)
        return (
            Post.objects.filter(
                tag_status=self.TAG_OK,
                top_type=self.top_type,
                top_color=self.top_color,
                bottom_type=self.bottom_type,
                bottom_color=self.bottom_color,
                created_date__gte=start,
                created_date__lt=self.created_date,
            )
            .exclude(pk=self.pk)
            .order_by('-created_date')
        )

"""F3: 날짜·태그 검색 (웹 블로그와 REST API 가 같은 함수를 사용)."""
from datetime import date, datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

TAG_FIELDS = ('top_type', 'top_color', 'bottom_type', 'bottom_color', 'outer_type', 'outer_color')


def filter_posts(queryset, params):
    """지원 파라미터
    - date=YYYY-MM-DD : 그 날짜(한국 시간)에 촬영한 기록
    - days=N          : 최근 N일 기록
    - tag=청바지       : 태그 필드 중 하나라도 일치 (공백으로 여러 개 -> AND)
    """
    d = (params.get('date') or '').strip()
    if d:
        try:
            day = date.fromisoformat(d)
        except ValueError:
            return queryset.none()
        tz = timezone.get_current_timezone()
        start = timezone.make_aware(datetime.combine(day, time.min), tz)
        queryset = queryset.filter(created_date__gte=start, created_date__lt=start + timedelta(days=1))

    days = (params.get('days') or '').strip()
    if days.isdigit():
        queryset = queryset.filter(created_date__gte=timezone.now() - timedelta(days=int(days)))

    for word in (params.get('tag') or '').replace('#', ' ').split():
        q = Q()
        for f in TAG_FIELDS:
            q |= Q(**{f: word})
        queryset = queryset.filter(q)
    return queryset

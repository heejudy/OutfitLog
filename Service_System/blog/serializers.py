import json

from django.utils import timezone

from blog.models import Post
from rest_framework import serializers


class JSONStringField(serializers.JSONField):
    """multipart 업로드에서는 JSON 이 문자열로 오므로 문자열이면 파싱, 응답은 객체 그대로."""

    def to_internal_value(self, data):
        if isinstance(data, str):
            try:
                data = json.loads(data) if data.strip() else None
            except ValueError:
                self.fail('invalid')
        return super().to_internal_value(data)


class PostSerializer(serializers.ModelSerializer):
    # F2/F3: 앱이 바로 쓸 수 있도록 계산 필드 제공
    tags = serializers.ListField(child=serializers.CharField(), read_only=True)
    outfit_label = serializers.CharField(read_only=True)
    similar_recent = serializers.SerializerMethodField()
    tag_raw = JSONStringField(required=False, allow_null=True)

    class Meta:
        model = Post
        fields = (
            'id',
            'uid',
            'author',
            'title',
            'text',
            'created_date',
            'published_date',
            'image',
            'image_back',
            'top_type',
            'top_color',
            'bottom_type',
            'bottom_color',
            'outer_type',
            'outer_color',
            'tag_status',
            'tag_raw',
            'tags',
            'outfit_label',
            'similar_recent',
        )
        # created_date 는 쓰기 허용: 오프라인 재전송 시에도 "실제 촬영 시각"이 유지되도록 함
        read_only_fields = ('id', 'author')
        extra_kwargs = {
            # 중복 검사는 ViewSet.create 에서 200 응답으로 처리하므로 기본 unique 검증은 제외
            'uid': {'validators': [], 'required': False, 'allow_null': True},
        }

    def get_similar_recent(self, obj):
        """F3: 최근 N일 안의 유사 코디 기록 (id, 날짜, 앞모습 이미지)."""
        request = self.context.get('request')
        items = []
        for p in obj.similar_recent()[:5]:
            url = p.image.url if p.image else None
            if url and request is not None:
                url = request.build_absolute_uri(url)
            items.append({'id': p.id, 'created_date': timezone.localtime(p.created_date).isoformat(), 'title': p.title, 'image': url})
        return items

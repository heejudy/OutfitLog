from django import forms
from .models import Post


class PostForm(forms.ModelForm):
    class Meta:
        model = Post
        # 태그가 틀렸을 때 웹에서 직접 고칠 수 있도록 태그 필드도 편집 가능
        # (F2 정확도 측정은 LLM 원본 응답 tag_raw 기준이므로 수정해도 측정값에 영향 없음)
        fields = ('title', 'text', 'top_type', 'top_color', 'bottom_type', 'bottom_color',
                  'outer_type', 'outer_color', 'tag_status')

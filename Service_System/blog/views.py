from django.conf import settings
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from .filters import filter_posts
from .forms import PostForm
from .models import Post
from .serializers import PostSerializer


def post_list(request):
    # 최근 촬영 순 + F3 날짜·태그 검색 (?date=2026-12-01, ?tag=청바지)
    posts = Post.objects.filter(published_date__lte=timezone.now()).order_by('-created_date')
    posts = filter_posts(posts, request.GET)
    return render(request, 'blog/post_list.html', {
        'posts': posts,
        'q_tag': request.GET.get('tag', ''),
        'q_date': request.GET.get('date', ''),
        'similar_days': settings.SIMILAR_DAYS,
    })


def post_detail(request, pk):
    post = get_object_or_404(Post, pk=pk)
    return render(request, 'blog/post_detail.html', {
        'post': post,
        'similar': post.similar_recent(),
        'similar_days': settings.SIMILAR_DAYS,
    })


def post_new(request):
    if request.method == "POST":
        form = PostForm(request.POST)
        if form.is_valid():
            post = form.save(commit=False)
            post.author = request.user
            post.published_date = timezone.now()
            post.save()
            return redirect('post_detail', pk=post.pk)
    else:
        form = PostForm()
    return render(request, 'blog/post_edit.html', {'form': form})


def post_edit(request, pk):
    post = get_object_or_404(Post, pk=pk)
    if request.method == "POST":
        form = PostForm(request.POST, instance=post)
        if form.is_valid():
            post = form.save(commit=False)
            post.author = request.user
            post.published_date = timezone.now()
            post.save()
            return redirect('post_detail', pk=post.pk)
    else:
        form = PostForm(instance=post)
    return render(request, 'blog/post_edit.html', {'form': form})


def js_test(request):
    return render(request, 'blog/js_test.html', {})


class IntruderImage(viewsets.ModelViewSet):
    """게시(POST)·이미지 목록/획득(GET) REST API.

    - GET  /api_root/Post/                      목록 (2-4)
    - GET  /api_root/Post/?date=YYYY-MM-DD      F3 날짜 검색
    - GET  /api_root/Post/?tag=청바지            F3 태그 검색
    - GET  /api_root/Post/{id}/                 1건 획득 (2-4)
    - GET  /api_root/Post/{id}/similar/         F3 최근 N일 유사 코디
    - GET  /api_root/Post/tags/                 F3 앱 검색 화면용 태그 목록
    - POST /api_root/Post/                      엣지 게시 (앞·뒤 사진 + 태그)
    """
    queryset = Post.objects.all()
    serializer_class = PostSerializer

    def get_queryset(self):
        qs = Post.objects.all().order_by('-created_date')
        if self.action == 'list':
            qs = filter_posts(qs, self.request.query_params)
        return qs

    def create(self, request, *args, **kwargs):
        # 공통과제2 편의 기능: 같은 uid 재전송 시 새 게시물을 만들지 않음 (멱등 업로드)
        uid = request.data.get('uid')
        if uid:
            existing = Post.objects.filter(uid=uid).first()
            if existing is not None:
                serializer = self.get_serializer(existing)
                return Response(serializer.data, status=status.HTTP_200_OK)
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.save(
            author=self.request.user,
            published_date=serializer.validated_data.get('published_date') or timezone.now()
        )

    @action(detail=True, methods=['get'])
    def similar(self, request, pk=None):
        post = self.get_object()
        items = post.similar_recent()
        data = self.get_serializer(items, many=True).data
        return Response({
            'id': post.id,
            'days': settings.SIMILAR_DAYS,
            'similar_recent': len(data) > 0,
            'results': data,
        })

    @action(detail=False, methods=['get'])
    def tags(self, request):
        counts = {}
        for p in Post.objects.filter(tag_status=Post.TAG_OK):
            for t in p.tags:
                counts[t] = counts.get(t, 0) + 1
        ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        return Response([{'tag': t, 'count': c} for t, c in ordered])

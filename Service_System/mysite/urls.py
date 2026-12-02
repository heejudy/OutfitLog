from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.conf.urls.static import static
from rest_framework.authtoken.views import obtain_auth_token

from blog.views import protected_media

urlpatterns = [
    path('admin/', admin.site.urls),
    path('accounts/', include('django.contrib.auth.urls')),  # 로그인·로그아웃
    path('', include('blog.urls')),
    path('api-token-auth/', obtain_auth_token),
    # 사진은 로그인(웹)·토큰(앱) 확인 후에만. PythonAnywhere Web 탭에 /media/ 매핑을 두지 말 것
    re_path(r'^media/(?P<path>.+)$', protected_media, name='media'),
]

urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

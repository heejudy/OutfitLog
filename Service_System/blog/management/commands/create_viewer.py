"""보기 전용 계정 만들기 (교수님 확인용).

    python manage.py create_viewer viewer        # 비밀번호를 물어봄
    python manage.py create_viewer viewer --reset # 이미 있으면 비밀번호만 바꿈

로그인해서 착장 목록·상세만 볼 수 있고, 글 쓰기·고치기·관리자 페이지·REST API 는 쓸 수 없다.
"""
import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = '보기 전용(관리자 아님) 계정을 만들거나 비밀번호를 바꿉니다.'

    def add_arguments(self, parser):
        parser.add_argument('username')
        parser.add_argument('--reset', action='store_true', help='이미 있는 계정의 비밀번호를 바꿈')
        parser.add_argument('--password', help='테스트용. 실제로는 생략해서 입력받으세요 (셸 기록에 남음)')

    def handle(self, username, reset=False, password=None, **opts):
        User = get_user_model()
        user = User.objects.filter(username=username).first()
        if user is not None and not reset:
            raise CommandError(f"'{username}' 계정이 이미 있습니다. 비밀번호를 바꾸려면 --reset 을 붙이세요.")
        if user is not None and (user.is_staff or user.is_superuser):
            raise CommandError(f"'{username}' 은 관리자 계정이라 보기 전용으로 바꾸지 않습니다.")

        if password is None:
            password = getpass.getpass('비밀번호: ')
            if password != getpass.getpass('비밀번호 확인: '):
                raise CommandError('비밀번호가 서로 다릅니다.')
        if user is None:
            user = User(username=username, is_staff=False, is_superuser=False)
        try:
            validate_password(password, user)
        except ValidationError as e:
            raise CommandError(' '.join(e.messages))

        user.set_password(password)
        user.save()
        self.stdout.write(self.style.SUCCESS(f"보기 전용 계정 '{username}' 준비 완료"))

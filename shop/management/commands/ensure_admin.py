"""Create the first superuser from env vars, if it does not exist (used by build.sh on Render,
where there is no interactive shell). Needs DJANGO_SUPERUSER_USERNAME + DJANGO_SUPERUSER_PASSWORD."""
import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create a superuser from DJANGO_SUPERUSER_USERNAME / DJANGO_SUPERUSER_PASSWORD if missing"

    def handle(self, *a, **kw):
        name, pw = os.environ.get("DJANGO_SUPERUSER_USERNAME"), os.environ.get("DJANGO_SUPERUSER_PASSWORD")
        if not (name and pw):
            self.stdout.write("ensure_admin: DJANGO_SUPERUSER_USERNAME / _PASSWORD not set -- skipped")
            return
        User = get_user_model()
        if User.objects.filter(username=name).exists():
            self.stdout.write(f"ensure_admin: {name} already exists")
            return
        User.objects.create_superuser(name, password=pw)
        self.stdout.write(self.style.SUCCESS(f"ensure_admin: created superuser {name}"))

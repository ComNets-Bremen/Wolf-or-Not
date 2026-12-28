from django.core.management.base import BaseCommand

from simplelabel.cleanup import cleanup


class Command(BaseCommand):
    help = "Remove old IP addresses of votes, failed logins and expired sessions"

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"Removed the IP address of {cleanup()} votes"))

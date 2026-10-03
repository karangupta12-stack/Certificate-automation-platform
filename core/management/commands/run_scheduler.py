import signal

from apscheduler.schedulers.blocking import BlockingScheduler
from django.core.management.base import BaseCommand
from django.conf import settings
from django_apscheduler.jobstores import DjangoJobStore

from core.services.scheduler import reconcile_scheduled_campaigns


_scheduler = None


def reconcile_scheduled_jobs():
    reconcile_scheduled_campaigns(_scheduler)


class Command(BaseCommand):
    help = 'Run the persistent scheduled campaign worker.'

    def handle(self, *args, **options):
        global _scheduler
        scheduler = BlockingScheduler(
            timezone=settings.TIME_ZONE,
            jobstores={'default': DjangoJobStore()},
        )
        _scheduler = scheduler

        def shutdown(signum, frame):
            if scheduler.running:
                scheduler.shutdown(wait=False)

        signal.signal(signal.SIGTERM, shutdown)
        signal.signal(signal.SIGINT, shutdown)
        reconcile_scheduled_jobs()
        scheduler.add_job(
            reconcile_scheduled_jobs,
            trigger='interval',
            seconds=30,
            id='scheduled-campaign-reconciliation',
            replace_existing=True,
        )
        self.stdout.write(self.style.SUCCESS('Scheduled campaign scheduler started.'))
        scheduler.start()

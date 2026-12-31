from django.core.mail import send_mail
from django.core.management.base import BaseCommand

from core.models import Facility, FacilityMembership as FM
from core.transfers import facility_alerts


class Command(BaseCommand):
    help = "Email stock and task counts to facility admins and managers."

    def handle(self, *args, **options):
        sent = 0
        for facility in Facility.objects.filter(is_active=True):
            alerts = facility_alerts(facility)
            if not alerts:
                continue
            body = "\n".join(f"{label}: {count}" for label, count, _ in alerts)
            for member in FM.objects.filter(
                    facility=facility, status=FM.Status.ACTIVE, user__is_active=True,
                    role__in=[FM.Role.FACILITY_ADMIN, FM.Role.MANAGER]).select_related("user"):
                sent += send_mail(f"PharmaGuard alerts: {facility.name}", body, None, [member.user.email])
        self.stdout.write(f"{sent} alert email(s) processed.")

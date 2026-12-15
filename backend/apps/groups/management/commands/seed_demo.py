"""Creates a demo savings group for trying the app locally. Development only: refuses to run unless VC_DEBUG=true.

    python manage.py seed_demo

Everyone gets the password below. Phone numbers: 0970000001 (Alice, administrator and chairperson),
0970000002 (Bob, treasurer), 0970000003 (Carol, member), 0970000004 (Dan, chairperson).
"""

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.chat import services as chat
from apps.compliance.services import accept_documents, current_required_documents
from apps.cycles import services as cycles
from apps.cycles.models import ContributionObligation
from apps.groups import services as groups
from apps.groups.models import GroupMembership, Role
from apps.payments import services as payments

DEMO_PASSWORD = "Demo-Savings-2027"
PEOPLE = [
    ("+260970000001", "Alice Banda"),
    ("+260970000002", "Bob Phiri"),
    ("+260970000003", "Carol Mwale"),
    ("+260970000004", "Dan Mwale"),
]


class Command(BaseCommand):
    help = "Create a demo group with an active cycle, payments and chat (development only)."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_demo only runs in development (VC_DEBUG=true).")
        if User.objects.filter(phone=PEOPLE[0][0]).exists():
            self.stdout.write("Demo data already exists; nothing to do.")
            return
        with transaction.atomic():
            self._seed()
        self.stdout.write(self.style.SUCCESS(
            "Demo group 'Tiyende Pamodzi' created. Sign in as 0970000001 (Alice) ... 0970000004 (Dan); "
            "the password is DEMO_PASSWORD in apps/groups/management/commands/seed_demo.py."
        ))

    def _seed(self):
        docs = [d.id for d in current_required_documents()]
        users = []
        for phone, name in PEOPLE:
            user = User.objects.create_user(phone, DEMO_PASSWORD, name)
            user.phone_verified_at = timezone.now()
            user.save(update_fields=["phone_verified_at"])
            accept_documents(user, docs)
            users.append(user)
        alice, bob, carol, dan = users

        founder = groups.create_group(alice, name="Tiyende Pamodzi", description="Kalingalinga savings group. We meet on Saturdays.")
        group = founder.group
        members = {"alice": founder}
        for key, user in (("bob", bob), ("carol", carol), ("dan", dan)):
            members[key] = GroupMembership.objects.create(group=group, user=user)
        groups.assign_role(members["bob"], Role.TREASURER, alice)
        groups.assign_role(members["dan"], Role.CHAIRPERSON, alice)

        version = cycles.create_rule_draft(group, alice, {"savings_policy": "fixed", "savings_amount": "200"})
        cycles.publish_rule_version(version, alice)
        cycle = cycles.create_cycle(group, alice, name="2027 first half", start_date=timezone.localdate() - timedelta(days=10))
        cycle_members = {key: cycles.accept_cycle_rules(cycle, m) for key, m in members.items()}
        cycles.activate_cycle(cycle, alice)
        cycle.refresh_from_db()

        today = timezone.localdate()
        for n, key in enumerate(("alice", "carol", "dan"), start=1):
            cm = cycle_members[key]
            payment = payments.submit_payment(cm, cm.membership.user, provider="mtn_momo", amount=Decimal("200"),
                                              payment_date=today - timedelta(days=3), provider_reference=f"MP27DEMO{n:04d}")
            obligation = ContributionObligation.objects.get(cycle_member=cm, period__number=1)
            payments.verify_payment(group, payment.id, bob,
                                    [{"type": "savings", "amount": Decimal("200"), "obligation_id": obligation.id}])
        # One still waiting for the treasurer.
        payments.submit_payment(cycle_members["carol"], carol, provider="airtel_money", amount=Decimal("150"),
                                payment_date=today, provider_reference="AM27DEMO0001")

        chat.post_message(members["alice"], "Welcome to our group on VillageCycle! Please record your payments here.",
                          kind="announcement")
        chat.post_message(members["carol"], "Muli bwanji! I sent my savings by MTN this morning.")
        chat.post_message(members["bob"], "Thank you Carol, I have verified it.")

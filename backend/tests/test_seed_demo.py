"""The demo seed is for local development only."""

import pytest
from django.core.management import CommandError, call_command

from apps.accounts.models import User
from apps.chat.models import GroupMessage
from apps.groups.models import Group
from apps.payments.models import Payment


def test_refuses_outside_development(settings):
    settings.DEBUG = False
    with pytest.raises(CommandError):
        call_command("seed_demo")
    assert not User.objects.exists()


def test_builds_a_usable_demo_group_once(settings):
    settings.DEBUG = True
    call_command("seed_demo")
    call_command("seed_demo")  # second run changes nothing
    group = Group.objects.get()
    assert group.memberships.count() == 4
    assert group.cycles.get().status == "active"
    assert Payment.objects.filter(status="verified").count() == 3
    assert Payment.objects.filter(status="submitted").count() == 1
    assert GroupMessage.objects.count() == 3
    assert User.objects.get(phone="+260970000001").check_password("Demo-Savings-2027")

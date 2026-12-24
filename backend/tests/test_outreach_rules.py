from types import SimpleNamespace

from app.routers.outreach import block_reason, profile_complete
from app.tasks.outreach_tasks import org_key_for

SAVED = SimpleNamespace(status="saved")


def lead(**kwargs):
    return SimpleNamespace(**({"is_mock": False, "org_type": "vendor"} | kwargs))


def test_mock_leads_are_always_blocked():
    assert "demo data" in block_reason(lead(is_mock=True), SAVED)


def test_events_and_unsaved_leads_are_blocked():
    assert "event" in block_reason(lead(org_type="event"), SAVED)
    assert "Save this lead" in block_reason(lead(), None)
    assert block_reason(lead(), SAVED) is None


def test_profile_must_have_every_required_field():
    full = dict(sender_name="Sam", company="Ssaye", offer="x", call_to_action="y", postal_address="z", signature="")
    assert profile_complete(SimpleNamespace(**full))
    assert not profile_complete(SimpleNamespace(**(full | {"postal_address": "  "})))
    assert not profile_complete(None)


def test_org_key_identifies_an_organization_by_its_own_site():
    assert org_key_for("https://www.Bakery.com/shop") == "bakery.com"
    assert org_key_for("bakery.com") == org_key_for("http://bakery.com/contact")
    assert org_key_for("https://facebook.com/bakery") is None
    assert org_key_for(None) is None

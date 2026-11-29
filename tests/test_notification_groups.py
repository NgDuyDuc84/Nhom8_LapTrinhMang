from core.interfaces import NetInterface
from core.arp_scanner import ScanEntry
from db import database, repository
from services import baseline, alerts
from services.scan_loop import ScanLoop


def test_40_new_devices_in_one_scan():
    iface = NetInterface(
        "Wi-Fi", "test", "192.168.1.9",
        "255.255.255.0", "192.168.1.1",
        "00:11:22:33:44:55",
        False, True, 7, "profile-home"
    )

    baseline.finish_baseline()

    entries = [
        ScanEntry(
            f"192.168.1.{20 + i}",
            f"00:11:22:33:55:{i:02x}"
        )
        for i in range(40)
    ]

    emitted = []

    loop = ScanLoop(
        interface_resolver=lambda: iface,
        scanner=lambda _: entries,
        on_alert=emitted.append
    )

    loop.scan_once()

    stored = repository.list_alerts(limit=100)

    assert len(stored) == 40
    assert len(emitted) == 40
    assert len({a.id for a in stored}) == 40
    assert len({a.device_mac for a in stored}) == 40
    assert all(a.group_id for a in stored)
    assert len({a.group_id for a in stored}) == 1
    assert {a.id for a in emitted} == {a.id for a in stored}
    assert {a.group_id for a in emitted} == {a.group_id for a in stored}

    first_group = stored[0].group_id

    print("First scan: 40 devices, 40 alerts, 1 group")

    loop.scan_once()

    assert len(repository.list_alerts(limit=100)) == 40
    assert len(emitted) == 40

    print("Repeated scan: no duplicate alerts")

    entries.append(
        ScanEntry(
            "192.168.1.100",
            "00:11:22:33:66:01"
        )
    )

    loop.scan_once()

    stored = repository.list_alerts(limit=100)

    assert len(stored) == 41
    assert len(emitted) == 41
    assert len({a.group_id for a in stored}) == 2

    new_alert = next(
        a for a in stored
        if a.device_mac == "00:11:22:33:66:01"
    )

    assert new_alert.group_id != first_group

    print("Next scan: new group created")

    database.close()

    stored = repository.list_alerts(limit=100)

    assert len(stored) == 41
    assert len({a.group_id for a in stored}) == 2

    print("Database persistence: PASS")


def test_danger_alert_is_not_grouped():
    alert = alerts.raise_anomaly(
        "danger",
        "TEST DANGER",
        "00:11:22:33:77:01",
        kind="gateway_change"
    )

    assert alert is not None
    assert alert.id is not None
    assert alert.group_id == ""

    stored = repository.list_alerts(limit=100)

    assert len(stored) == 1
    assert stored[0].level == "danger"
    assert stored[0].group_id == ""

    print("Danger alert remains independent: PASS")


def test_group_cards_pagination_and_search():
    from models import Alert

    group_id = "test-group-40"

    for i in range(40):
        alert = Alert(
            level="warning",
            message=f"TEST DEVICE {i + 1:02d}",
            device_mac=f"00:11:22:33:55:{i:02x}",
            kind="stranger",
            group_id=group_id
        )
        repository.add_alert(alert)

    danger = Alert(
        level="danger",
        message="TEST GATEWAY",
        kind="gateway_change"
    )
    repository.add_alert(danger)

    cards = repository.list_alert_cards()

    assert len(cards) == 2

    group = next(
        (alert, count)
        for alert, count in cards
        if alert.group_id == group_id
    )

    assert group[1] == 40

    print("40 devices displayed as 1 group card: PASS")
    print("Danger alert displayed separately: PASS")

    members = repository.list_alert_group(group_id)

    assert len(members) == 40
    assert len({a.id for a in members}) == 40

    print("Group contains all 40 devices: PASS")

    results = repository.list_alert_cards(
        query="TEST DEVICE 17"
    )

    assert len(results) == 1
    assert results[0][0].group_id == group_id
    assert results[0][1] == 40

    print("Search returns the complete group: PASS")

    page1 = repository.list_alert_cards(limit=1)
    page2 = repository.list_alert_cards(limit=1, offset=1)
    page3 = repository.list_alert_cards(limit=1, offset=2)

    assert len(page1) == 1
    assert len(page2) == 1
    assert len(page3) == 0
    assert page1[0][0].id != page2[0][0].id

    print("Group pagination: PASS")

    members_page1 = repository.list_alert_group(
        group_id, limit=20
    )
    members_page2 = repository.list_alert_group(
        group_id, limit=20, offset=20
    )

    ids1 = {a.id for a in members_page1}
    ids2 = {a.id for a in members_page2}

    assert len(ids1) == 20
    assert len(ids2) == 20
    assert not ids1.intersection(ids2)

    print("Member pagination: PASS")

    repository.acknowledge_alert(members[0].id)

    group = next(
        a for a, count in repository.list_alert_cards()
        if a.group_id == group_id
    )

    assert not group.acknowledged

    for member in members:
        repository.acknowledge_alert(member.id)

    group = next(
        a for a, count in repository.list_alert_cards()
        if a.group_id == group_id
    )

    assert group.acknowledged

    print("Group acknowledgement status: PASS")

    assert len(repository.list_alerts(limit=100)) == 41

    print("All original records preserved: PASS")


def test_acknowledge_entire_group():
    from models import Alert
    import pytest

    for i in range(40):
        repository.add_alert(Alert(
            level="warning",
            message=f"DEVICE {i+1}",
            kind="stranger",
            group_id="group-A"
        ))

    repository.add_alert(Alert(
        level="warning",
        message="OTHER GROUP",
        kind="stranger",
        group_id="group-B"
    ))

    repository.add_alert(Alert(
        level="danger",
        message="GATEWAY ALERT",
        kind="gateway_change"
    ))

    repository.acknowledge_alert_group("group-A")

    members = repository.list_alert_group("group-A")

    assert len(members) == 40
    assert all(a.acknowledged for a in members)

    print("All 40 group members acknowledged: PASS")

    other = repository.list_alert_group("group-B")
    assert len(other) == 1
    assert not other[0].acknowledged

    print("Other groups unaffected: PASS")

    stored = repository.list_alerts(limit=100)

    danger = next(a for a in stored if a.level == "danger")
    assert not danger.acknowledged

    print("Danger alert unaffected: PASS")

    with pytest.raises(ValueError):
        repository.acknowledge_alert_group("")

    assert len(stored) == 42

    print("All original records preserved: PASS")

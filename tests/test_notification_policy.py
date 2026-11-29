from ui.desktop_notifications import NotificationPolicy

def test_notification_policy():
    t = [0]
    p = NotificationPolicy(lambda: t[0])
    assert not p.accept("startup")
    assert p.accept("danger", danger=True)
    t[0] = 31
    assert sum(p.accept("group40") for _ in range(40)) == 1
    assert all(p.accept(i) for i in range(4))
    assert not p.accept("overflow")
    assert p.accept("urgent", danger=True)
    assert not p.accept("disabled", danger=True, enabled=False)
    t[0] = 92
    assert p.accept("later")

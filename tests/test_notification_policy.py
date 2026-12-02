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


def test_demo_can_skip_startup_wait_without_bypassing_rate_limit_or_settings():
    clock = [0]
    policy = NotificationPolicy(lambda: clock[0])
    assert not policy.accept("live")
    assert not policy.accept("disabled", enabled=False, skip_startup=True)
    assert all(policy.accept(i, skip_startup=True) for i in range(5))
    assert not policy.accept("sixth", skip_startup=True)
    assert policy.retry_delay(skip_startup=True) == 60
    clock[0] = 61
    assert policy.accept("sixth", skip_startup=True)

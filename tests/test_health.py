from core.health import health_error


def test_health_ok_when_all_checks_pass():
    assert (
        health_error(
            network_ok=True,
            bot_running=True,
            window_found=True,
            row_count=10,
            group_title="bot-test",
            allowed_groups=("bot-test",),
            allowed_aliases=(),
        )
        is None
    )


def test_health_reports_network_failure():
    assert "network" in health_error(
        network_ok=False,
        bot_running=True,
        window_found=True,
        row_count=10,
        group_title="bot-test",
        allowed_groups=("bot-test",),
        allowed_aliases=(),
    )


def test_health_reports_missing_bot():
    assert "bot" in health_error(
        network_ok=True,
        bot_running=False,
        window_found=True,
        row_count=10,
        group_title="bot-test",
        allowed_groups=("bot-test",),
        allowed_aliases=(),
    )


def test_health_reports_missing_window_and_ocr():
    assert "window" in health_error(
        network_ok=True,
        bot_running=True,
        window_found=False,
        row_count=0,
        group_title="",
        allowed_groups=("bot-test",),
        allowed_aliases=(),
    )
    assert "OCR" in health_error(
        network_ok=True,
        bot_running=True,
        window_found=True,
        row_count=0,
        group_title="",
        allowed_groups=("bot-test",),
        allowed_aliases=(),
    )


def test_health_reports_wrong_group():
    err = health_error(
        network_ok=True,
        bot_running=True,
        window_found=True,
        row_count=10,
        group_title="some-other-chat",
        allowed_groups=("bot-test",),
        allowed_aliases=("今年一起发大财",),
    )
    assert "whitelisted" in err

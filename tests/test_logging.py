from logging_setup import redact, setup_logging


def test_redact_deepseek_key():
    assert redact("key=sk-abc123 rest") == "key=sk-*** rest"


def test_redact_keeps_other_text():
    assert redact("hello") == "hello"


def test_setup_logging_creates_file(tmp_path):
    logger = setup_logging(str(tmp_path), "INFO")
    logger.info("hello")
    assert (tmp_path / "bot.log").exists()

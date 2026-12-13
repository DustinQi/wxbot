import pytest

from app import AlreadyRunningError, acquire_single_instance_lock


def test_single_instance_lock(tmp_path):
    path = str(tmp_path / "bot.lock")
    first = acquire_single_instance_lock(path)
    with pytest.raises(AlreadyRunningError):
        acquire_single_instance_lock(path)
    first.close()
    second = acquire_single_instance_lock(path)
    second.close()

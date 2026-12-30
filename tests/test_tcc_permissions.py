import sqlite3

from core.tcc_permissions import system_events_authorized


SCHEMA = """
CREATE TABLE access (
    service TEXT,
    client TEXT,
    client_type INTEGER,
    auth_value INTEGER,
    auth_reason INTEGER,
    auth_version INTEGER,
    csreq BLOB,
    policy_id INTEGER,
    indirect_object_identifier_type INTEGER,
    indirect_object_identifier TEXT,
    indirect_object_code_identity BLOB,
    flags INTEGER,
    last_modified INTEGER,
    pid INTEGER,
    pid_version INTEGER,
    boot_uuid TEXT,
    last_reminded INTEGER
)
"""


def _db(tmp_path, rows):
    path = tmp_path / "TCC.db"
    connection = sqlite3.connect(path)
    connection.executescript(SCHEMA)
    connection.executemany(
        "INSERT INTO access (service, client, auth_value, "
        "indirect_object_identifier) VALUES (?, ?, ?, ?)",
        rows,
    )
    connection.commit()
    connection.close()
    return path


def test_system_events_authorized_accepts_allow_row(tmp_path):
    path = _db(
        tmp_path,
        [
            (
                "kTCCServiceAppleEvents",
                "/usr/local/bin/python3.11",
                2,
                "com.apple.systemevents",
            )
        ],
    )
    assert (
        system_events_authorized(
            path, executable="/usr/local/bin/python3.11"
        )
        is True
    )


def test_system_events_authorized_denied_or_missing(tmp_path):
    path = _db(
        tmp_path,
        [
            (
                "kTCCServiceAppleEvents",
                "/usr/local/bin/python3.11",
                0,
                "com.apple.systemevents",
            )
        ],
    )
    assert (
        system_events_authorized(
            path, executable="/usr/local/bin/python3.11"
        )
        is False
    )
    assert (
        system_events_authorized(
            path, executable="/usr/local/bin/python3.12"
        )
        is False
    )


def test_system_events_authorized_ignores_other_apple_events(tmp_path):
    path = _db(
        tmp_path,
        [
            (
                "kTCCServiceAppleEvents",
                "/usr/local/bin/python3.11",
                2,
                "com.apple.finder",
            )
        ],
    )
    assert (
        system_events_authorized(
            path, executable="/usr/local/bin/python3.11"
        )
        is False
    )


def test_system_events_authorized_unknown_when_db_unreadable(tmp_path):
    assert (
        system_events_authorized(
            tmp_path / "missing.db",
            executable="/usr/local/bin/python3.11",
        )
        is None
    )

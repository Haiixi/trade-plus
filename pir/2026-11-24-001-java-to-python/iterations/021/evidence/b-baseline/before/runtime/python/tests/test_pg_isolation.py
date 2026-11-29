from pg_isolation import connection_identity, is_disposable_database_name


def test_only_explicit_disposable_database_names_are_accepted():
    for name in ("tradepulse_test", "pir_auth", "tp_tmp", "sandbox", "test"):
        assert is_disposable_database_name(name), name
    for name in ("tradepulse", "latest", "production", "contest"):
        assert not is_disposable_database_name(name), name


def test_connection_identity_normalizes_default_port_and_localhost_alias():
    assert connection_identity("postgresql://u:p@localhost/db") == connection_identity(
        "postgresql://u:p@127.0.0.1:5432/db"
    )
    assert connection_identity("postgresql://u:p@db:5433/db") != connection_identity(
        "postgresql://u:p@db:5432/db"
    )
    assert connection_identity("postgresql://u:p@db/one") != connection_identity(
        "postgresql://u:p@db/two"
    )


def test_guard_rejects_the_same_database_via_a_connection_alias():
    import pytest

    from pg_isolation import DisposableDatabaseGuard

    shared = "postgresql://u:p@127.0.0.1:5432/tradepulse_test"
    alias = "postgresql://u:p@localhost/tradepulse_test"
    with pytest.raises(RuntimeError, match="must not target"):
        with DisposableDatabaseGuard(alias, shared):
            pass

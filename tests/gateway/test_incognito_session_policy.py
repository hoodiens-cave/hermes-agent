"""Incognito launch policy, session-context export and the redactions it drives (end to end:
``tests/e2e/core/history/test_incognito_session.py``)."""
import pytest


def test_incognito_is_a_frozen_boolean_launch_flag(tmp_path):
    from gateway.session_policy import CREATE_FIELDS, build_policy
    from persistence.core.errors import AuthorityRefusal
    assert 'incognito' in CREATE_FIELDS
    assert build_policy(dict(cwd=str(tmp_path), incognito=True), {}).incognito is True
    assert build_policy(dict(cwd=str(tmp_path)), {}).incognito is False
    with pytest.raises(AuthorityRefusal, match='invalid_params'):
        build_policy(dict(cwd=str(tmp_path), incognito='yes'), {})


def test_incognito_turn_reaches_child_env_hooks_and_metrics():
    from agent.shell_hooks import _incognito_turn as hook_incognito
    from gateway.session_context import bound_session_env, clear_session_vars, set_session_vars
    from hermes_cli.observability.relay_shared_metrics import _incognito_turn as metrics_incognito
    tokens = set_session_vars(session_key='k', session_id='s', incognito=True)
    try:
        assert bound_session_env('HERMES_SESSION_INCOGNITO') == '1'
        assert hook_incognito() and metrics_incognito()
    finally:
        clear_session_vars(tokens)
    assert bound_session_env('HERMES_SESSION_INCOGNITO') == ''
    tokens = set_session_vars(session_key='k', session_id='s')
    try:
        assert not hook_incognito() and not metrics_incognito()
    finally:
        clear_session_vars(tokens)


def test_incognito_launch_keeps_its_message_out_of_the_spawn_ledger(monkeypatch):
    from hermes_cli.process_identity import _ledger_argv
    argv = ['hermes', 'chat', '-q', 'my private question']
    assert _ledger_argv(argv) == 'hermes chat -q my private question'
    monkeypatch.setenv('HERMES_INCOGNITO', '1')
    assert _ledger_argv(argv) == 'hermes <incognito>'


def test_incognito_env_flag_rides_session_create(monkeypatch):
    from hermes_cli.gateway_chat import env_launch_flags
    monkeypatch.delenv('HERMES_INCOGNITO', raising=False)
    assert 'incognito' not in env_launch_flags()
    monkeypatch.setenv('HERMES_INCOGNITO', '1')
    assert env_launch_flags().get('incognito') is True


def test_secure_retirement_drops_the_retained_reply():
    import json
    import sqlite3
    from persistence.sqlite.conversation._store.retirement import SECURE_RETIREMENT, _compact_result
    from persistence.sqlite.conversation._store.terminal import RESULT_PREFIX, load_result
    con = sqlite3.connect(':memory:')
    con.execute('CREATE TABLE state_meta(key TEXT PRIMARY KEY, value TEXT)')
    stored = {'result': {'final_response': 'secret reply', 'completed': True, 'messages': [{'role': 'user'}]}}
    for aid in ('plain', 'secure'):
        con.execute('INSERT INTO state_meta VALUES(?,?)', (RESULT_PREFIX + aid, json.dumps(stored)))
    _compact_result(con, 'plain')
    token = SECURE_RETIREMENT.set(True)
    try:
        _compact_result(con, 'secure')
    finally:
        SECURE_RETIREMENT.reset(token)

    def result(aid):
        return load_result(con.execute('SELECT value FROM state_meta WHERE key=?', (RESULT_PREFIX + aid,)).fetchone()[0])
    assert result('plain')['result']['final_response'] == 'secret reply'  # exact retries keep their reply
    assert 'final_response' not in result('secure')['result'] and result('secure')['result']['completed'] is True


def test_an_orphaned_incognito_session_ends_at_once(monkeypatch):
    """A Desktop window closed for good (or a killed terminal) leaves no viewer: an incognito session skips the
    minutes-long reattach grace, even when ``orphan_end_grace_s`` is 0, and a stopped owner's leftovers end at boot."""
    from gateway import session_viewer_close as close
    incognito = {'incog'}
    monkeypatch.setattr(close, 'authority_persistence', lambda authority: object())
    monkeypatch.setattr(close, 'orphan_candidate', lambda authority, sid: True)
    monkeypatch.setattr(close, '_incognito', lambda store, sid: sid in incognito)
    monkeypatch.setattr(close, '_idle_s', lambda authority, sid: 0.0)
    for grace in (300.0, 0.0):
        monkeypatch.setattr(close, 'orphan_close_grace', lambda authority, startup=False, g=grace: g)
        assert close._orphan_grace(None, 'incog') == close.INCOGNITO_ORPHAN_GRACE_S
        assert close._orphan_grace(None, 'plain') == grace
        delays = close.startup_orphan_delays(None, ['incog', 'plain'])
        assert delays['incog'] == close.INCOGNITO_ORPHAN_GRACE_S
        assert ('plain' in delays) is bool(grace)

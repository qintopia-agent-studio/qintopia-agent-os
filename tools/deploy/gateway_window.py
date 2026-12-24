"""Offline acceptance boundary. No production adapter or authority to issue requests."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'runtime/hermes'))
from restart_anan import Deferred, drain_and_restart


def rehearse(host, base, target, *, clock, sleep):
    """Use the existing reversible Hermes drain under an independent delivery hold."""
    old = host.snapshot()
    if host.current() != base or not host.ready(old, base) or base == target:
        raise Deferred('base_not_ready')
    prior_tasks = host.tasks()
    host.hold()
    changed = False

    def switch():
        nonlocal changed
        if not host.fenced() or host.pending() or host.current() != base:
            raise Deferred('not_quiescent')
        host.backup_and_verify()
        if not host.fenced() or host.pending() or host.current() != base:
            raise Deferred('state_changed')
        changed = True
        host.promote(target)
        check(target, old['pid'])

    def check(version, previous_pid):
        now = host.snapshot()
        if (host.current() != version or not host.ready(now, version)
                or now['pid'] == previous_pid or not host.fenced()
                or not host.bindings_intact()):
            raise Deferred('load_not_proved')

    try:
        drain_and_restart(host, host.snapshot, switch, home=host.home, pid=old['pid'],
                          clock=clock, sleep=sleep, timeout=10)
    except Deferred:
        if not changed:
            raise
        # Only a positively identified candidate can be rolled back. An unknown
        # acknowledgement or writer leaves the durable hold for reconciliation.
        if host.current() != target or not host.fenced() or host.pending():
            raise Deferred('recovery_required')
        current_pid = host.snapshot()['pid']
        host.promote(base)
        check(base, current_pid)
        if host.ledger_changed() or host.read_drain_request(home=host.home) is not None:
            raise Deferred('verify_ledger_before_resume')
        host.restore(prior_tasks)
        return 'rolled_back'
    check(target, old['pid'])
    if host.pending() or host.ledger_changed():
        raise Deferred('verify_ledger_before_resume')
    host.restore(prior_tasks)
    return 'verified'

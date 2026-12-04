import pytest

from supurge.app.state import (
    ActionState, AppState, Event, InvalidTransition, StateMachine, transition_action,
)


@pytest.mark.parametrize(
    "start,event,kwargs,end",
    [
        (AppState.START, Event.LOCK_ACQUIRED, {}, AppState.LOADING_RULES),
        (AppState.LOADING_RULES, Event.RULES_LOADED, {}, AppState.SCANNING),
        (AppState.LOADING_RULES, Event.DEFAULT_RULES_INVALID, {}, AppState.EXIT),
        (AppState.SCANNING, Event.SCAN_FINISHED, {}, AppState.READY),
        (AppState.SCANNING, Event.SCAN_CANCELLED, {}, AppState.READY),
        (AppState.READY, Event.SELECTION_CHANGED, {}, AppState.READY),
        (AppState.READY, Event.AGE_CHANGED, {}, AppState.READY),
        (AppState.READY, Event.REPORT, {}, AppState.REPORTING),
        (AppState.REPORTING, Event.REPORT_CLOSED, {}, AppState.READY),
        (AppState.READY, Event.CLEAN, {"selected_count": 1}, AppState.CONFIRMATION),
        (AppState.READY, Event.RESCAN, {}, AppState.SCANNING),
        (AppState.CONFIRMATION, Event.CANCEL, {}, AppState.READY),
        (AppState.CONFIRMATION, Event.CONFIRM, {"needs_sudo": True}, AppState.PASSWORD),
        (AppState.CONFIRMATION, Event.CONFIRM, {"needs_sudo": False}, AppState.RUNNING),
        (AppState.PASSWORD, Event.PASSWORD_CORRECT, {}, AppState.RUNNING),
        (AppState.RUNNING, Event.EXECUTION_FINISHED, {}, AppState.SUMMARY),
        (AppState.RUNNING, Event.EXECUTION_CANCELLED, {}, AppState.SUMMARY),
        (AppState.RUNNING, Event.LOG_FAILED, {}, AppState.SUMMARY),
        (AppState.SUMMARY, Event.UNDO, {}, AppState.SUMMARY),
        (AppState.SUMMARY, Event.RESCAN, {}, AppState.SCANNING),
        (AppState.SUMMARY, Event.EXIT, {}, AppState.EXIT),
    ],
)
def test_ust_durum_gecisleri(start, event, kwargs, end):
    machine = StateMachine(state=start)
    result = machine.dispatch(event, **kwargs)
    assert result.previous is start
    assert result.current is end
    assert machine.state is end


def test_bos_secim_temizleme_baslatmaz():
    machine = StateMachine(state=AppState.READY)
    result = machine.dispatch(Event.CLEAN, selected_count=0)
    assert machine.state is AppState.READY
    assert result.warning


def test_sifre_3_yanlis_denemede_onay_paneline_doner_ve_sudoyu_dislar():
    machine = StateMachine(state=AppState.PASSWORD)
    machine.dispatch(Event.PASSWORD_WRONG)
    machine.dispatch(Event.PASSWORD_WRONG)
    result = machine.dispatch(Event.PASSWORD_WRONG)
    assert machine.state is AppState.CONFIRMATION
    assert machine.sudo_excluded
    assert result.exclude_sudo


def test_sifre_iptali_sudoyu_dislar():
    machine = StateMachine(state=AppState.PASSWORD)
    result = machine.dispatch(Event.PASSWORD_CANCELLED)
    assert machine.state is AppState.CONFIRMATION
    assert result.exclude_sudo
    assert machine.sudo_excluded


def test_sifre_dogruysa_denemeleri_sifirlar():
    machine = StateMachine(state=AppState.PASSWORD, password_attempts=2)
    machine.dispatch(Event.PASSWORD_CORRECT)
    assert machine.state is AppState.RUNNING
    assert machine.password_attempts == 0


def test_tabloda_olmayan_gecis_reddedilir():
    machine = StateMachine(state=AppState.START)
    with pytest.raises(InvalidTransition):
        machine.dispatch(Event.REPORT)


@pytest.mark.parametrize(
    "start,end",
    [
        (ActionState.PENDING, ActionState.REVALIDATING),
        (ActionState.REVALIDATING, ActionState.RUNNING),
        (ActionState.REVALIDATING, ActionState.SKIPPED),
        (ActionState.REVALIDATING, ActionState.ERROR),
        (ActionState.RUNNING, ActionState.DONE),
        (ActionState.RUNNING, ActionState.SKIPPED),
        (ActionState.RUNNING, ActionState.ERROR),
    ],
)
def test_eylem_alt_durumlari(start, end):
    assert transition_action(start, end) is end


@pytest.mark.parametrize(
    "start,end",
    [
        (ActionState.PENDING, ActionState.RUNNING),
        (ActionState.REVALIDATING, ActionState.DONE),
        (ActionState.DONE, ActionState.RUNNING),
        (ActionState.SKIPPED, ActionState.ERROR),
        (ActionState.ERROR, ActionState.DONE),
    ],
)
def test_gecersiz_eylem_alt_durumlari_reddedilir(start, end):
    with pytest.raises(InvalidTransition):
        transition_action(start, end)



def test_yeni_temizlik_oturumu_onceki_sudo_dislamasini_sifirlar():
    machine = StateMachine(
        state=AppState.READY, password_attempts=2, sudo_excluded=True
    )
    machine.dispatch(Event.CLEAN, selected_count=1)
    assert machine.state is AppState.CONFIRMATION
    assert machine.password_attempts == 0
    assert not machine.sudo_excluded

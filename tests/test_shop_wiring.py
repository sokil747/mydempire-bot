"""Shop wiring: config knobs, scheduler hook, /packs command."""

from datetime import datetime, timezone


def test_config_defaults():
    import config
    import intervals

    assert config.PACK_BUY_AUTO is True
    assert config.PACK_MAX_PER_TICK == 3
    assert intervals.PACK_CHECK_INTERVAL_SECONDS == 3600


def test_run_pack_check_uses_real_config():
    import config
    import shop

    assert shop._pack_max() == config.PACK_MAX_PER_TICK


def test_scheduler_has_pack_check():
    import main

    assert callable(main._check_pack_auto)


def test_packs_command_registered():
    import main

    handlers = [
        h for h in main.dp.message.handlers
        for f in (h.filters or [])
        if getattr(getattr(f, "callback", f), "commands", None)
        and "packs" in getattr(getattr(f, "callback", f), "commands")
    ]
    names = {getattr(h.callback, "__name__", "") for h in handlers}
    assert names == {"cmd_packs"}


def test_other_pack_commands_not_shadowed():
    import main
    from tests.test_iib_wiring import _command_filters

    diwali = [h for h in main.dp.message.handlers
              for f in _command_filters(h) if "diwali" in (f.commands or ())]
    assert {getattr(h.callback, "__name__", "") for h in diwali} == {"cmd_diwali"}

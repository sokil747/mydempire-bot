"""Config and interval knobs for the IIB free-IIC feature."""

import config
import intervals


def test_iib_defaults():
    assert config.IIB_ENABLED is True
    assert config.IIB_TARGET_INDUSTRY == "auto"
    assert config.IIB_SCORE_UPDATES == 36
    assert config.IIB_HISTORY_CSV == ""
    assert intervals.IIB_CHECK_MIN_SECONDS == 2 * 3600 + 60
    assert intervals.IIB_TICK_GAP_SECONDS == 900
    assert intervals.IIB_GRANT_MAX_ATTEMPTS == 8
    assert intervals.IIB_SETTLE_CHECK_SECONDS == 3600

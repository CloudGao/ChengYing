import numpy as np
import pytest

from loop_report import trend


def test_settling():
    t = np.arange(0, 7200, 5)
    y = np.where(t < 600, t, 600) + (t % 2)
    result = trend(t, y, 32)
    assert not result['flag']
    assert result['peak'] == 601


def test_slow_growth():
    t = np.arange(0, 7200, 5)
    result = trend(t, t // 600, 32)
    assert result['change'] == 10 and result['flag']


def test_step_after_warmup():
    t = np.arange(0, 7200, 5)
    assert trend(t, np.where(t < 3600, 100, 145), 32)['flag']


def test_missing_resource_samples():
    t = np.arange(0, 6000, 5)
    with pytest.raises(ValueError):
        trend(t, t, 10)

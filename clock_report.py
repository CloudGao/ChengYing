"""Validate complete 30-minute traces. Missing data are never treated as zero."""
import csv
import json
import sys
import numpy as np


def summarize(rows):
    if len(rows) < 2:
        raise ValueError('empty trace')
    def column(key):
        return np.array([float(r[key]) if r[key] not in ("", None) else np.nan for r in rows])
    pos, wall, av, drops, speed, paused, buffering = map(
        column, ('media', 'wall', 'av_ms', 'drops', 'speed', 'paused', 'buffering'))
    if not np.all(np.isfinite([pos, wall, speed, paused, buffering, drops])):
        raise ValueError('missing clock or state')
    if pos[0] > 1 or pos[-1] < 1809.8 or np.any(np.diff(pos) < 0) or np.any(np.diff(wall) <= 0):
        raise ValueError('incomplete or discontinuous run')
    steady = (pos >= 5) & (pos < 1805)
    valid = steady & np.isfinite(av)
    if not valid.any():
        raise ValueError('no A/V measurements')
    minute = ((pos[valid] - 5) // 60).astype(int)
    bins = [av[valid][minute == k] for k in range(30)]
    if min(map(len, bins)) < 480:
        raise ValueError('insufficient coverage in at least one minute')
    medians = [float(np.median(part)) for part in bins]
    p95 = float(np.percentile(abs(av[valid]), 95))
    drift = medians[-1] - medians[0]
    trend = float(np.polyfit(pos[valid], av[valid], 1)[0] * 1800)
    missing = int(np.sum(steady & ~valid))
    elapsed = float(np.interp(1805, pos, wall) - np.interp(5, pos, wall))
    gap = float(np.diff(wall[valid]).max())
    blocked = int(np.count_nonzero(paused + buffering))
    ok = bool(p95 <= 50 and abs(drift) <= 1000/24 and abs(trend) <= 1000/24 and
              not missing and gap < 1 and not blocked and np.all(speed == 1) and abs(elapsed-1800)<1)
    return dict(passed=ok, valid_samples=int(valid.sum()), missing=missing, steady_wall_s=elapsed,
                max_sample_gap_s=gap, av_abs_p95_ms=p95, av_abs_max_ms=float(max(abs(av[valid]))),
                first_last_median_delta_ms=drift, fitted_change_ms=trend, minute_medians_ms=medians,
                drops=int(drops[-1]), paused_or_buffering=blocked)


if __name__ == '__main__':
    with open(sys.argv[1], newline='') as f:
        report = summarize(list(csv.DictReader(f)))
    print(json.dumps(report, indent=2))
    sys.exit(0 if report['passed'] else 1)

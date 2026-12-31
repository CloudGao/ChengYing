"""Cross-check media continuity, process lifetime, and Windows resource trends."""
import csv
import json
from pathlib import Path
import sys

import numpy as np


def trend(times, values, threshold):
    # Compare medians of non-overlapping 10 minute windows after warm-up.
    windows = [values[(times >= s) & (times < s+600)] for s in range(600, 7200, 600)]
    if min(map(len, windows)) < 100:
        raise ValueError('incomplete resource history')
    medians = np.array([np.median(w) for w in windows])
    fitted = float(np.polyfit(np.arange(len(medians)), medians, 1)[0] * (len(medians)-1))
    change = float(medians[-1]-medians[0])
    # Small repeated steps can signal a leak even when far below the size limit.
    increasing = int(np.sum(np.diff(medians) > 0))
    flag = bool(max(fitted, change) > threshold or (increasing >= 9 and change > 0))
    return dict(medians=medians.tolist(), change=change, fitted_change=fitted,
                peak=int(values.max()), increasing_windows=increasing, flag=flag)


def read(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def report(root):
    state = json.loads((root / 'exit.json').read_text())
    log = read(root / 'playback.csv')
    samples = read(root / 'resources.csv')
    if not log or not samples:
        raise ValueError('empty record')
    elapsed = np.array([float(r['elapsed']) for r in log])
    pos = np.array([float(r['position']) for r in log])
    loops = np.array([int(r['loops']) for r in log])
    media = pos + 10*loops
    if not np.all(np.isfinite([elapsed, pos])) or np.any(np.diff(elapsed) <= 0):
        raise ValueError('invalid timestamps')
    if (elapsed[0] > .5 or elapsed[-1] < 7200 or loops[0] != 0 or
            not np.array_equal(np.diff(loops), (np.diff(pos) < -5).astype(int))):
        raise ValueError('invalid duration or wraps')
    audio = sorted(set(r['audio'] for r in log))
    video = sorted(set(r['video'] for r in log))
    av = [abs(float(r['av_ms'])) for r in log if r['av_ms']]
    if not av or not np.isfinite(av).all():
        raise ValueError('no usable A/V data')
    buckets = {}
    for row in samples:
        t = float(row['wall'])
        group = buckets.setdefault(t, {})
        pid = int(row['pid'])
        if pid in group:
            raise ValueError('duplicate PID sample')
        group[pid] = row
    if not {pid for group in buckets.values() for pid in group} <= {state['pid'], *state['descendants']}:
        raise ValueError('unknown process')
    times = np.array(list(buckets))
    if (times[0] > 10 or times[-1] < 7190 or np.diff(times).max() > 15 or
            np.any(np.diff(times) <= 0)):
        raise ValueError('missing process samples')
    metrics = {}
    for key, threshold in [('rss', 64*1024**2), ('private', 64*1024**2), ('handles', 32), ('threads', 8)]:
        total = np.array([sum(int(r[key]) for r in group.values()) for group in buckets.values()])
        metrics[key] = trend(times, total, threshold)
    gap = float(np.diff(elapsed).max())
    delta = float(media[-1]-media[0]-elapsed[-1])
    restarts = int(log[-1]['restarts']) if 'restarts' in log[-1] else None
    counts_match = restarts is not None and restarts == int(loops[-1])+1
    passed = bool(state['exit_code'] == 0 and not state['survivors'] and not state['parent_alive']
                  and state['seconds'] >= 7200 and gap < 2 and abs(delta) < 10 and counts_match
                  and np.diff(media).min() >= 0 and np.diff(media).max() < 2
                  and '' not in audio+video and 'null' not in audio+video
                  and not any(m['flag'] for m in metrics.values()))
    return dict(passed=passed, exit=state, samples=len(log), elapsed=float(elapsed[-1]),
                loops=int(loops[-1]), restarts=restarts, counts_match=counts_match,
                max_gap_s=gap, media_minus_wall_s=delta,
                audio=audio, video=video, missing_av=len(log)-len(av),
                av_ms_p95=float(np.percentile(av, 95)),
                max_reported_drops=max(int(r['drops']) for r in log if r['drops']),
                peak_single_process_wset=max(int(r['peak_wset']) for r in samples),
                resources=metrics)


if __name__ == '__main__':
    result = report(Path(sys.argv[1]))
    print(json.dumps(result, indent=2))
    sys.exit(0 if result['passed'] else 1)

import pytest
from clock_report import summarize


@pytest.fixture
def rows():
    return [dict(media=i/10, wall=i/10+.25, av_ms='0', speed=1, drops='0',
                 paused='0', buffering='0') for i in range(18100)]


def test_stable(rows):
    assert summarize(rows)['passed']


def test_missing(rows):
    rows[100]['av_ms'] = ''
    report = summarize(rows)
    assert report['missing'] == 1 and not report['passed']


def test_drift_below_p95_limit(rows):
    for row in rows:
        row['av_ms'] = row['media'] / 1800 * 48
    report = summarize(rows)
    assert report['av_abs_p95_ms'] < 50 and not report['passed']


def test_constant_error(rows):
    for row in rows:
        row['av_ms'] = -51
    assert not summarize(rows)['passed']


def test_incomplete(rows):
    with pytest.raises(ValueError):
        summarize(rows[:-50])


def test_hole(rows):
    del rows[4000:4350]
    with pytest.raises(ValueError):
        summarize(rows)



def test_stage_windows():
    from steady_report import stage_summary,buffer_summary
    rows=[dict(elapsed=i,ahead=(i-5)//60+1,drops=0,stages={'sr':[3,1,3]}) for i in range(5,605)]
    rows[0]['stages']['sr']=[2,2,9]
    assert stage_summary(rows)['sr']==dict(snapshots=600,median_p50_ms=1,median_p95_ms=3,peak_p95_ms=9)
    assert [w['median'] for w in buffer_summary(rows)]==list(range(1,11))
    with pytest.raises(ValueError): buffer_summary(rows[:-20])
    rows[1]['stages']['sr']=[5,4,3]
    with pytest.raises(ValueError): stage_summary(rows)


def test_steady_output_speed_is_separate_from_playback_gate():
    from steady_report import summarize
    head=dict(output=[3840,2160,60])
    samples=[dict(elapsed=i,media=i*.99,drops=int(i>=300),av_ms=.1,ahead=1+i*.02,
                  blocked=False,cues=i,translations=i) for i in range(610)]
    tail=dict(final=603,all_on_gate=False,pipe_eof=608)
    sample=summarize([head,*samples,tail])
    assert sample['speed']==pytest.approx(.99)
    assert sample['buffer_end_speed']==pytest.approx(1.01)
    assert sample['steady_drop_fraction']==pytest.approx(1/36000)
    assert not sample['full_gate'] and not sample['producer_eof_inside_interval']
    head['output']=[3840,2160,0]
    with pytest.raises(ValueError): summarize([head,*samples,tail])


def test_quality_pressure_and_recovery():
    from policy import AdaptiveQuality
    g=AdaptiveQuality()
    options=dict(sr=True,motion=2,repair=True,mask=True,voice=.5,clean=.7)
    g.configure(options,'auto')
    assert g.sample(0,0,1,1,0,False) is None
    assert g.sample(1,1,.6,1,0,True) is None
    lower=g.sample(2,1.8,.2,1,0,True)
    assert not lower['sr'] and lower['voice']==.5 and lower['motion']==2
    assert g.requested==options and g.ratio==pytest.approx(.5)
    for now in range(4,18,2):
        assert g.sample(now,now-.2,1,1,0,False) is None
    assert g.sample(18,17.8,1,1,0,False)==options
    lower=g.sample(20,19.8,.2,1,0,False)
    assert lower['sr'] and not lower['motion']
    assert lower['voice']==.5


@pytest.mark.parametrize('mode',['strict','advise'])
def test_quality_fixed_modes(mode):
    from policy import AdaptiveQuality
    g=AdaptiveQuality()
    g.configure(dict(sr=True,voice=1),mode)
    for t in range(10):
        assert g.sample(t,0,0,1,t*3,True) is None
    assert g.advice==(mode=='advise')
    assert not g.suspended and g.memory_retry(10) is None


def test_quality_lock_and_memory_retry():
    from policy import AdaptiveQuality
    g=AdaptiveQuality()
    g.configure(dict(sr=True,motion=2,voice=1),'auto','sr')
    retry=g.memory_retry(2)
    assert retry['sr'] and not retry['motion'] and retry['_tile']==512
    assert g.memory_retry(3) is None
    g.configure(dict(repair=True,mask=True,exclude=(.1,.2,.3,.4),voice=1),'auto')
    retry=g.reduce(4)
    assert not retry['repair'] and 'mask' not in retry and 'exclude' not in retry
    assert retry['voice']==1
    g.configure(dict(sr=True),'auto')
    assert g.reduce(0)=={}


def test_quality_does_not_count_seeks_or_full_cache_as_pressure():
    from policy import AdaptiveQuality
    g=AdaptiveQuality()
    g.configure(dict(sr=True),'auto')
    for t in range(0,20,2):
        assert g.sample(t,t*2,1,2,0,False) is None
    assert g.ratio==1
    assert g.sample(20,1,0,2,4,False) is None
    assert g.ratio is None
    assert g.sample(22,3,0,1,8,False) is None
    assert g.sample(30,3,0,1,9,False) is None
    assert g.sample(32,5,0,1,13,False)=={}

def test_memory_pressure_tiles_before_suspending():
    from policy import AdaptiveQuality,memory_pressure
    gb=1024**3
    assert memory_pressure(2*gb,12*gb)
    assert not memory_pressure(gb,2*gb)
    assert not memory_pressure(-1,gb)
    g=AdaptiveQuality()
    g.configure(dict(sr=True,voice=1),'auto')
    assert g.sample(0,0,1,1,0,False,True) is None
    assert g.sample(2,2,1,1,0,False,True)['_tile']==512
    assert not g.sample(4,4,1,1,0,False,True)['sr']
    for t in range(6,38,2):
        result=g.sample(t,t,1,1,0,False)
    assert result['sr'] and '_tile' not in result


def test_mux_window_counts_only_completed_packets():
    from steady_report import mux_summary
    pairs=[[i*500000,i*500000] for i in range(1220)]
    report=mux_summary([dict(mux_us=pairs)],2,len(pairs))
    assert report['speed']==1 and report['per_minute']==[120]*10
    pairs[1210][0]+=1
    assert mux_summary([dict(mux_us=pairs)],2,len(pairs))['frames']==1199
    for bad in (pairs[:-1],pairs[::-1],pairs[:5]+[[2500000,2800000]]+pairs[6:]):
        with pytest.raises(ValueError): mux_summary([dict(mux_us=bad)],2,len(pairs))


def test_mux_audit_independent_of_full_gate_and_rejects_drain():
    from steady_report import summarize
    head=dict(strict=True,output=[320,180,2],initial_cues=0,initial_translations=0)
    samples=[dict(elapsed=i,media=i,drops=0,av_ms=.1,ahead=3,
                  blocked=False,cues=i,translations=i) for i in range(610)]
    counts=dict(sr=1220,motion=609,voice=5,detect=610,mask_pixels=1,repair=610,clean=610)
    tail=dict(final=609.99,all_on_gate=False,counts=counts,drop_rate=0,av_ms_p95=.1,
              observed=True,translations=609,blocked=False)
    trace=dict(mux_us=[[i*500000-3000000,i*500000] for i in range(1220)])
    records=[head,*samples,trace,tail]
    good=summarize(records)
    assert good['processing_gate'] and not good['full_gate']
    for obj,key,bad in [(head,'strict',False),(samples[605],'ahead',1),(counts,'voice',0),(counts,'clean',1),(tail,'final',604),
                        (tail,'blocked',True),(tail,'drop_rate',.005),(tail,'av_ms_p95',51),
                        (tail,'observed',False),(trace['mux_us'][1216],0,605000001)]:
        old=obj[key]
        obj[key]=bad
        assert not summarize(records)['processing_gate']
        obj[key]=old

def test_worker_environment_is_preserved(monkeypatch):
    import os
    import subprocess
    import sys
    from process_launch import launch

    monkeypatch.setenv('CUDA_VISIBLE_DEVICES', 'parent')
    env = dict(os.environ, CUDA_VISIBLE_DEVICES='')
    code = "import os; print(repr(os.environ['CUDA_VISIBLE_DEVICES']))"
    child = launch([sys.executable, '-c', code], env=env, stdout=subprocess.PIPE)
    assert child.communicate(timeout=20)[0].strip() == b"''"
    assert child.returncode == 0
    assert os.environ['CUDA_VISIBLE_DEVICES'] == 'parent'

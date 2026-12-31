"""Audit the predefined wall-clock interval [5,605] separately from startup."""
import json
import sys
import numpy as np


def stage_summary(steady):
    """Report the distribution of rolling-window percentiles, not raw-call percentiles."""
    names=('decode','upload','voice','detect','repair','clean','motion','sr','download','queue','encode_mux')
    result={}
    for name in names:
        values=[]
        for row in steady:
            sample=row.get('stages',{}).get(name)
            if sample is None: continue
            if (not isinstance(sample,list) or len(sample)!=3 or type(sample[0])!=int or
                    not 0<sample[0]<=65536 or not np.isfinite(sample).all() or
                    not 0<=sample[1]<=sample[2]):
                raise ValueError('invalid stage sample')
            values.append(sample)
        if values:
            data=np.array(values)
            result[name]=dict(snapshots=len(values),
                median_p50_ms=round(float(np.median(data[:,1])),4),
                median_p95_ms=round(float(np.median(data[:,2])),4),
                peak_p95_ms=round(float(data[:,2].max()),4))
    return result


def buffer_summary(steady):
    windows=[]
    for start in range(5,605,60):
        rows=[r for r in steady if start<=r['elapsed']<start+60]
        if len(rows)<55:
            raise ValueError('incomplete buffer window')
        values=[r['ahead'] for r in rows]
        windows.append(dict(start=start,minimum=round(min(values),4),
                            median=round(float(np.median(values)),4),
                            drops=rows[-1]['drops']-rows[0]['drops']))
    return windows


def mux_summary(records,fps,expected):
    """Count completed video packets in (5,605] on the shared monotonic clock.

    Only for the CFR, one-packet-per-frame, no-B-frame endurance fixture.
    Timestamp at mux return, including time blocked writing to the player.
    """
    pairs=[p for r in records for p in r.get('mux_us',[])]
    if not pairs: return None
    if type(expected)!=int or len(pairs)!=expected:
        raise ValueError('incomplete mux trace')
    if any(type(p)!=list or len(p)!=2 or any(type(v)!=int for v in p) for p in pairs):
        raise ValueError('invalid mux trace')
    ticks,pts=np.asarray(pairs,dtype=np.int64).T
    if np.any(np.diff(ticks)<0) or np.any(np.diff(pts)<=0):
        raise ValueError('unordered mux trace')
    error=np.abs(pts-np.arange(expected)*1e6/fps)
    if error.max()>1000: raise ValueError('output timestamp drift')
    indices=np.searchsorted(ticks,np.arange(5,606,60)*1000000,side='right')
    frames=int(indices[-1]-indices[0])
    return dict(frames=frames,required_frames=600*fps,speed=frames/(600*fps),
                per_minute=np.diff(indices).tolist(),total=len(pairs),
                last_completion_s=float(ticks[-1]/1e6),max_pts_error_us=float(error.max()))


def summarize(records):
    head=records[0]
    tail=records[-1]
    samples=[r for r in records if 'media' in r]
    if 'final' not in tail or not samples or samples[-1]['elapsed']<605:
        raise ValueError('incomplete run')
    t=np.array([r['elapsed'] for r in samples])
    m=np.array([r['media'] for r in samples])
    if not np.all(np.isfinite([t,m])) or np.any(np.diff(t)<=0) or np.any(np.diff(m)<0):
        raise ValueError('non-monotone trace')
    steady=[r for r in samples if 5<=r['elapsed']<=605]
    if len(steady)<595 or np.diff(t).max()>2:
        raise ValueError('missing samples')
    first,last=np.interp([5,605],t,m)
    gaps=sum(r['av_ms'] is None or r['ahead'] is None for r in steady)
    if gaps:
        raise ValueError('missing sync or buffer data')
    buffer=np.array([r['ahead'] for r in steady])
    if not np.isfinite(buffer).all():
        raise ValueError('invalid cache data')
    result=dict(media_start=float(first),media_end=float(last),speed=float((last-first)/600),
                drops=steady[-1]['drops']-steady[0]['drops'],
                av_p95_ms=float(np.percentile([abs(r['av_ms']) for r in steady],95)),
                blocked_samples=sum(bool(r['blocked']) for r in steady),
                ahead_first=float(buffer[0]),ahead_last=float(buffer[-1]),ahead_min=float(buffer.min()),
                start_cues=head.get('initial_cues'), start_translations=head.get('initial_translations'),
                end_cues=steady[-1]['cues'],end_translations=steady[-1]['translations'],
                full_gate=tail['all_on_gate'])
    for k in ('cues','translations'):
        values=[r[k] for r in steady]
        if any(b<a for a,b in zip(values,values[1:])):
            raise ValueError('subtitle state reset')
        boundaries=[next(r[k] for r in reversed(samples) if r['elapsed']<=a) for a in range(5,606,60)]
        result[k+'_per_minute']=[b-a for a,b in zip(boundaries,boundaries[1:])]
    # After the producer exits the player retains its last snapshot.
    result['stages']=stage_summary([r for r in steady if r['elapsed']<tail.get('pipe_eof',float('inf'))])
    result['buffer_per_minute']=buffer_summary(steady)
    if 'output' in head:
        width,height,fps=head['output']
        if not all(type(v)==int and v>0 for v in (width,height,fps)):
            raise ValueError('invalid output format')
        # A player clock is paced by audio. Report production separately:
        # the end of the buffered interval advances while packets arrive.
        ends=m+np.array([r['ahead'] for r in samples],dtype=float)
        first_end,last_end=np.interp([5,605],t,ends)
        if not np.isfinite([first_end,last_end]).all():
            raise ValueError('missing buffer endpoints')
        result['output']=head['output']
        result['steady_drop_fraction']=result['drops']/(600*fps)
        result['buffer_end_speed']=float((last_end-first_end)/600)
        result['producer_eof_inside_interval']=tail.get('pipe_eof',float('inf'))<=605
        mux=mux_summary(records,fps,tail.get('counts',{}).get('sr'))
        if mux is not None:
            result['mux']=mux
            counts=tail['counts']
            result['processing_checks']=dict(
                complete=abs(mux['total']/fps-tail['final'])<.1,
                active_playback=bool(np.all(np.diff(m)>0)),
                continuous_dialogue=all(n>0 for n in result['cues_per_minute']+result['translations_per_minute']),
                fixed_quality=head.get('strict') is True,
                throughput=mux['frames']>=mux['required_frames'],
                buffer_retained=bool(last_end-last>=first_end-first and buffer.min()>0),
                uninterrupted=not result['blocked_samples'] and tail.get('blocked') is False,
                drops=0<=result['steady_drop_fraction']<.005 and 0<=tail['drop_rate']<.005,
                sync=result['av_p95_ms']<=50 and tail['av_ms_p95']<=50,
                video_audio=counts.get("clean",0)*2==mux["total"] and all(counts.get(k,0)>0 for k in
                    ('voice','detect','mask_pixels','repair','clean','sr','motion')),
                subtitles=tail.get('observed') is True and
                    samples[-1]['cues']==tail['translations']>0 and
                    result['end_cues']>result['start_cues'] and
                    result['end_translations']>result['start_translations'])
            result['processing_gate']=all(result['processing_checks'].values())
    return result


if __name__=='__main__':
    with open(sys.argv[1], encoding='utf-8-sig') as source:
        report=summarize([json.loads(line) for line in source if line.startswith('{')])
    print(json.dumps(report,indent=2))

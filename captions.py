import json, re, urllib.request, urllib.parse, urllib.error, time
from pathlib import Path
import av, numpy as np, pysubs2 as sub

from assets import BASIC as ROOT, MANUAL

def subtitles(path,stream=None):
    if stream is None:
        return sub.load(str(path),encoding='utf-8-sig')
    result=sub.SSAFile()
    with av.open(str(path)) as src:
        track=src.streams[stream]
        if track.type!='subtitle' or track.codec_context.name not in ('ass','ssa','subrip','mov_text','webvtt'):
            raise ValueError('图形字幕请使用原轨或听写')
        for p in src.demux(track):
            if p.pts is None: continue
            start=round(1000*(float(p.pts*p.time_base)-(src.start_time or 0)/1e6))
            for line in p.decode():
                text=line.ass.decode().split(',',8)[-1]
                result.append(sub.SSAEvent(start=start,end=start+round(1000*(p.duration or 0)*p.time_base),text=text))
    return result

def speech_cut(samples):
    """Choose a low-energy pause near the end of a 12s buffer (16 kHz)."""
    end=min(len(samples),192000)
    if end<192000: return end
    windows=samples[:end].reshape(-1,320)
    energy=(windows**2).mean(axis=1)
    quiet=energy<max(1e-7,float(np.percentile(energy,90))*.003)
    groups=np.flatnonzero(np.diff(np.r_[False,quiet,False])).reshape(-1,2)
    for left,right in reversed(groups):
        if right>=400 and right-left>=12:
            return max(400,(left+right)//2)*320
    return (550+int(np.argmin(energy[550:])))*320

def speech_windows(frames,origin,start):
    data=[]
    anchor=None
    size=0
    for f in frames:
        if f.time is None: continue
        pts=f.time-origin
        pcm=f.to_ndarray().ravel()
        skip=max(0,round((start-pts)*16000))
        if skip>=len(pcm): continue
        pts+=skip/16000
        pcm=pcm[skip:]
        if data and abs(pts-anchor-size/16000)>.05:
            yield anchor,np.concatenate(data)
            data=[]
            size=0
        if not data: anchor=pts
        data.append(pcm)
        size+=len(pcm)
        while size>=192000:
            buf=np.concatenate(data)
            cut=speech_cut(buf)
            yield anchor,buf[:cut]
            anchor+=cut/16000
            size-=cut
            data=[buf[cut:]] if size else []
    if data: yield anchor,np.concatenate(data)

def trim_leading_pause(pcm,start,end):
    """Avoid displaying the next cue during a pause inherited from its predecessor."""
    left=max(0,round(start*16000))
    right=min(len(pcm),round(end*16000),left+24000)
    count=(right-left)//320
    if count<12: return start
    power=(pcm[left:left+320*count].reshape(-1,320)**2).mean(axis=1)
    floor=float(np.percentile(power,10))
    peak=float(np.percentile(power,95))
    if peak<max(1e-6,floor*4): return start
    audible=power>max(floor*2.2,peak*.003)
    candidates=np.flatnonzero(audible[:-1] & audible[1:])
    if not len(candidates): return start
    first=int(candidates[0])
    proposed=start+(first-2)*.02
    if first<8 or proposed>end-.16: return start
    return proposed

def timed_inference(session,name,fn,*args,**kwargs):
    import time
    started=time.perf_counter_ns()
    result=fn(*args,**kwargs)
    if 'timing' in session:
        session['timing'](name,(time.perf_counter_ns()-started)/1e6)
    return result


def recover_replies(model,pcm,segments,beam):
    """Recheck gaps in Japanese dialogue without replacing existing speech."""
    duration=len(pcm)/16000
    bounds=[(0.,0.)]+[(s.start,s.end) for s in segments]+[(duration,duration)]
    gaps=[(a,b) for (_,a),(b,_) in zip(bounds,bounds[1:]) if b-a>=2.5]
    if not gaps: return segments
    extra=[]
    retry,_=model.transcribe(pcm,language='ja',beam_size=beam,vad_filter=False,
                             condition_on_previous_text=False)
    for s in retry:
        text=s.text.strip()
        if not any(a<=s.start<s.end<=b+.001 for a,b in gaps): continue
        if not .25<=s.end-s.start<=5 or s.avg_logprob<-.85 or s.no_speech_prob>.65: continue
        if not re.search('[ぁ-ヿ一-鿿]',text) or len(text.strip('ー！？!?…'))<2: continue
        if re.search(r'ご視聴|チャンネル登録|字幕制作|(.{1,5})\1{3,}',text): continue
        if any(s.text.strip()==other.text.strip() for other in segments+extra): continue
        extra.append(s)
    return sorted(segments+extra,key=lambda s:s.start)

def transcribe(path,stream,start=0,language=None,folder=ROOT/'tiny',device='cpu',before_window=None,
               denoise=0,filtered=None,session=None,beam=3):
    if session is None: session={}
    if not 0<=denoise<=1: raise ValueError('无效的听写降噪强度')
    if denoise:
        from graph import Graph
        if 'cleaner' not in session:
            session['cleaner']=Graph({'voice':denoise,'_general':session.get('general',False)},device=device)
        cleaner=session['cleaner']
    key=session.get('asr_model')
    if key:
        import asr_engines as engines
        if key in engines.JAPANESE: language='ja'
        if key in engines.WHISPER:
            folder=engines.ROOT/key
        elif 'asr' not in session:
            session['asr']=engines.Recognizer(key,device,language)
    if 'asr' not in session:
        from faster_whisper import WhisperModel
        session['asr']=WhisperModel(str(folder),device=device,compute_type='float16' if device=='cuda' else 'int8',local_files_only=True)
    model=session['asr']
    if 'report' in session: session['report']('p1',getattr(model,'device',device).upper())
    with av.open(str(path)) as src:
        tr=src.streams[stream]
        if tr.type!='audio': raise ValueError('请选择音轨')
        origin=(src.start_time or 0)/1e6
        if start: src.seek(int((origin+start)*1e6))
        rs=av.AudioResampler(format='flt',layout='mono',rate=16000)
        last=start
        def frames():
            for frame in src.decode(tr): yield from rs.resample(frame)
            yield from rs.resample(None)
        japanese=language=='ja'
        for anchor,pcm in speech_windows(frames(),origin,start):
            if before_window is not None:
                before_window(anchor+len(pcm)/16000)
            if np.std(pcm)<.001: continue
            if denoise:
                clean=cleaner.audio(pcm[None,:],('FC',))[0]
                if clean.shape!=pcm.shape or not np.isfinite(clean).all():
                    raise ValueError('听写净化输出异常')
                if filtered: filtered('cpu' if session.get('general') else cleaner.device,len(clean))
                pcm=clean
            # Whisper returns a lazy iterator. Finish one bounded PCM window
            # before timing stops so subtitle pacing and translation are excluded.
            # Short replies and distant voices can fall below Silero's default.
            vad={'vad_parameters':dict(threshold=.32,min_silence_duration_ms=1200,
                                        speech_pad_ms=400)} if session.get('dialogue') else {}
            segments=timed_inference(session,'asr',lambda:list(
                model.transcribe(pcm,language=language,vad_filter=not MANUAL,beam_size=beam,**vad)[0]))
            if vad and not language and segments:
                sample=''.join(s.text for s in segments)
                if len(re.findall('[ぁ-ヿ]',sample))>=3: japanese=True
                elif len(sample)>12: japanese=False
            if vad and japanese and device=='cuda' and (not key or key in engines.WHISPER):
                segments=timed_inference(session,'asr_retry',recover_replies,model,pcm,segments,beam)
            window=[]
            for s in segments:
                onset=trim_leading_pause(pcm,s.start,s.end)
                left=round(max(last,anchor+onset)*1000)
                right=round((anchor+min(s.end,len(pcm)/16000))*1000)
                if right<=left or not s.text.strip(): continue
                window.append(sub.SSAEvent(start=left,end=right,text=s.text.strip()))
                last=right/1000
            for j,event in enumerate(window):
                if session.get('dialogue'):
                    # Never pull the next gated audio window just for context.
                    session['cue_time']=(event.start,event.end)
                    session['following']=[e.plaintext for e in window[j+1:j+3]
                                          if e.start-event.end<=6000]
                yield event

from translation_service import endpoint, translate_online, valid, terms_in, respects_terms
from translation_service import protect_terms,restore_terms

def numeric_choices(text):
    # Keep isolated words such as "one" or idioms untouched. Convert explicit
    # alternatives only, and never split hyphenated compound numbers.
    units='zero one two three four five six seven eight nine'.split()
    words=units+' ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split()
    lookup={word:str(i) for i,word in enumerate(words)}
    for tens,word in enumerate('twenty thirty forty fifty sixty seventy eighty ninety'.split(),2):
        lookup[word]=str(10*tens)
        for i,unit in enumerate(units[1:],1):
            lookup[word+'-'+unit]=str(10*tens+i)
    number='(?:'+'|'.join(sorted(lookup,key=len,reverse=True))+')'
    pattern=rf'(?<![\w-])({number})(\s+(?:or|versus|vs\.?)\s+)({number})(?![\w-])'
    return re.sub(pattern,lambda m:lookup[m[1].lower()]+m[2]+lookup[m[3].lower()],text,flags=re.I)

def numbers_match(source,text):
    import unicodedata
    def digits(s):
        return sorted(re.findall(r'\d+(?:[.:]\d+)*',unicodedata.normalize('NFKC',s)))
    expected=digits(source)
    if expected==digits(text): return True
    chinese='零一二三四五六七八九'
    def convert(m):
        phrase=m[0]
        if phrase in chinese: value=chinese.index(phrase)
        else:
            left,right=phrase.split('十')
            value=(chinese.index(left) if left else 1)*10+(chinese.index(right) if right else 0)
        return str(value) if str(value) in expected else phrase
    converted=re.sub(r'(?<![零一二三四五六七八九十百千万])(?:[一二三四五六七八九]?十[一二三四五六七八九]?|[零一二三四五六七八九])(?![零一二三四五六七八九十百千万])',convert,text)
    return expected==digits(converted)

def chinese_target(lang):
    return lang.strip().lower() in {'简体中文','中文','chinese','zh','zh-cn','simplified chinese'}

def messages(text,lang):
    if chinese_target(lang):
        return [dict(role='system',content='你是一名电影字幕翻译。识别原文语言，把当前字幕翻译成自然、准确的简体中文。保留人名原文和数字。只输出中文译文，不要回答问题或解释。'),
                dict(role='user',content='June went home.'),
                dict(role='assistant',content='June 回家了。'),
                dict(role='user',content=text)]
    return [dict(role='system',content=f'Translate the subtitle into {lang}. Respond only with its translation.'),
            dict(role='user',content=text)]

def local_translator(gguf,report=None,*,verbose=False):
    import os,sys
    prefer_gpu=(os.environ.get('CHENGYING_TRANSLATION_CPU')!='1' and
                (sys.platform=='darwin' or os.environ.get('CHENGYING_TRANSLATION_GPU')=='1'))
    if prefer_gpu and sys.platform=='win32' and 'llama_cpp' not in sys.modules:
        # Only the isolated speech worker opts into this sibling runtime.
        extra=Path(__file__).resolve().parent/'p2-cuda'
        if (extra/'llama_cpp'/'__init__.py').is_file():
            sys.path.insert(0,str(extra))
            try:
                import llama_cpp
            except (ImportError,RuntimeError,OSError):
                for name in tuple(sys.modules):
                    if name=='llama_cpp' or name.startswith('llama_cpp.'):
                        sys.modules.pop(name,None)
                prefer_gpu=False
                print('translation: optional runtime unavailable',file=sys.stderr,flush=True)
            finally:
                sys.path.remove(str(extra))
    import llama_cpp
    options=dict(model_path=str(gguf),n_ctx=2048,verbose=verbose,n_threads=4,n_threads_batch=4)
    if prefer_gpu:
        supports=getattr(llama_cpp,'llama_supports_gpu_offload',None)
        try:
            if supports and supports():
                model=llama_cpp.Llama(n_gpu_layers=-1,**options)
                if report: report('p2',('Metal' if sys.platform=='darwin' else 'GPU')+' 卸载请求已接受')
                print('translation: loaded with GPU offload requested',file=sys.stderr,flush=True)
                return model
        except (MemoryError,RuntimeError,ValueError,OSError):
            print('translation: GPU initialization failed, retrying CPU',file=sys.stderr,flush=True)
    model=llama_cpp.Llama(n_gpu_layers=0,**options)
    if report: report('p2','CPU')
    return model


def dialogue_prompt(line,lang,before,after,rules):
    target='简体中文' if chinese_target(lang) else lang
    instruction=(f'将电影字幕翻译成{target}。前文和后文仅用于判断词义、指代、称呼和语气。'
                 '只输出当前句的一行译文。不要翻译上下文、添加标签、解释或回答问题。保留数字。'+rules)
    before=list(before)
    after=list(after)
    while before or after:
        body=json.dumps(dict(前文=before,后文=after,当前句=line),ensure_ascii=False)
        if len((instruction+body).encode())<=1500:
            return [dict(role='system',content=instruction),dict(role='user',content=body)]
        if len(before)>=len(after): before.pop(0)
        else: after.pop()

def normalize_yen(line):
    """Convert unambiguous Japanese prices before checking numeric fidelity."""
    def amount(m):
        total=unit=0
        for ch in m[0][:-1]:
            if ch in '十百千':
                total+=(unit or 1)*{'十':10,'百':100,'千':1000}[ch]
                unit=0
            else:
                unit='零一二三四五六七八九'.index(ch)
        return str(total+unit)+'日元'
    digit='[一二三四五六七八九]'
    price=rf'(?<![\d万億兆〇零一二三四五六七八九十百千]){digit}?千(?:{digit}?百)?(?:{digit}?十)?{digit}?円'
    return re.sub(r'(?<=\d)円','日元',re.sub(price,amount,line))

def translate(lines,lang,url='',model='',key='',gguf=ROOT/'qwen.gguf',glossary=None,session=None,tokens=128):
    if url:
        yield from translate_online(enumerate(lines),lang,url,model,key,glossary=glossary)
        return
    if session is None: session={}
    if 'translator' not in session:
        session['translator']=local_translator(gguf,session['report']) if 'report' in session else local_translator(gguf)
    llm=session['translator']
    history=[]
    last_end=None
    for i,line in enumerate(lines):
        terms=terms_in(line,glossary)
        live_zh=session.get('dialogue') and chinese_target(lang)
        if live_zh and not terms:
            line=normalize_yen(line)
        check_chinese=chinese_target(lang) and re.search('[a-zA-Z]',line)
        source=numeric_choices(line) if check_chinese else line
        prompts=[messages(line,lang)]
        rules=''
        if terms: rules+=' Required literal translations: '+json.dumps(terms,ensure_ascii=False)
        if re.search(r'\d',source): rules+=' Keep every number in Arabic digits exactly as written.'
        prompts[0][0]['content']+=rules
        contextual=None
        if session.get('dialogue'):
            start,end=session['cue_time']
            if last_end is not None and (start<last_end or start-last_end>8000):
                history.clear()
            contextual=dialogue_prompt(line,lang,history,session['following'],rules)
            if contextual: prompts.insert(0,contextual)
            history=(history+[line])[-5:]
            last_end=end
            if live_zh and re.search('[ぁ-ヿ]',line):
                direct=[dict(role='system',content='把日语口语译成地道简体中文，注意关西方言和邀请语气。保留数字，只输出译文。'+rules),
                        dict(role='user',content=line)]
                # Negative questions in Kansai dialect often express invitations.
                if re.search(r'へん[?？。！!…]*$',line):
                    direct[1:1]=[dict(role='user',content='一緒に食べへん？'),
                                 dict(role='assistant',content='要不要一起吃？')]
                    prompts.insert(0,direct)
                elif '日元' in line:
                    prompts.insert(0,direct)
                else:
                    prompts.insert(1 if contextual else 0,direct)
        if check_chinese:
            prompts.append([dict(role='user',content='把下面这句话翻译成中文，只给出翻译结果。'+rules+'\n'+source)])
        elif terms or rules:
            prompts.append([dict(role='user',content=f'Translate into {lang}. '+rules+'\n'+source)])
        protected,mapping=protect_terms(source,terms) if terms else (None,{})
        if protected and mapping:
            prompts.append([dict(role='system',content=f'Translate to {lang}. Copy all uppercase codes and numbers verbatim. Return only the translation.'),
                            dict(role='user',content=protected)])
        for attempt,prompt in enumerate(prompts):
            if sum(len(m['content'].encode()) for m in prompt)>1800: continue
            response=timed_inference(session,'llm',llm.create_chat_completion,messages=prompt,temperature=0,max_tokens=tokens)
            try: text=response['choices'][0]['message']['content'].strip()
            except (KeyError,IndexError,TypeError,AttributeError): continue
            if prompt is contextual and ('\n' in text or re.match(r'^(前文|后文|当前句|译文)[:：]',text)):
                continue
            if mapping and attempt==len(prompts)-1:
                text=restore_terms(text,mapping)
            if not valid(text): continue
            if text.casefold()==line.strip().casefold() and not (live_zh and re.fullmatch('[一-鿿]+',text)): continue
            if live_zh and not terms:
                if '日元' in line and '日元' not in text: continue
                if re.search('[ぁ-ヿ]',text) or (re.search('[ぁ-ヿ]',line) and not re.search('[一-鿿]',text)): continue
                if prompt is contextual and len(line)<=4 and len(text)>max(8,len(line)*3): continue
            if check_chinese and not re.search('[一-鿿]',text): continue
            checked_text=text
            if live_zh and not terms and '2' in source:
                # Chinese classifiers take 两 rather than 二. Validate the
                # equivalent numeral without changing the displayed wording.
                checked_text=re.sub(r'两(?=[种个条件位次天张本名辆人])','二',text)
            if not respects_terms(text,terms) or not numbers_match(source,checked_text): continue
            yield i,text
            break

def render(cues,translations,mode):
    result=sub.SSAFile()
    for i,c in enumerate(cues):
        e=c.copy()
        target=translations.get(i)
        if target and mode:
            e.plaintext=(c.plaintext+'\n' if mode==2 else '')+target
        result.append(e)
    return result

def save(path,cues):
    fmt=Path(path).suffix[1:].lower()
    data=cues.to_string(fmt)
    with open(path,'x',encoding='utf-8') as f: f.write(data)

def compose(cues,translations,mode,*,layout=0,source_ms=0,target_ms=0,
            ass=True,font='Arial',size=44,color=0,outline=2,position=0,
            background=False,gap=0):
    """Build a presentation track without changing the editable cue indices."""
    result=sub.SSAFile()
    if ass:
        result.info.update(PlayResX='1280',PlayResY='720',WrapStyle='0')
        rgb=[(255,255,255),(255,230,154),(152,255,214)][color]
        for name,align in [('Default',[2,5,8][position]),('Upper',8),('Lower',2)]:
            result.styles[name]=sub.SSAStyle(
                fontname=font,fontsize=size,alignment=sub.Alignment(align),
                primarycolor=sub.Color(*rgb),outline=outline,shadow=0,
                borderstyle=3 if background else 1,
                outlinecolor=sub.Color(0,0,0,60 if background else 0),
                marginv=36,marginl=40,marginr=40)
    def add(c,delay,text,style='Default'):
        start=max(0,c.start+delay)
        end=c.end+delay
        if end>start:
            result.append(sub.SSAEvent(start=start,end=end,text=text,style=style))
    sep=r'\N'
    if ass and gap:
        sep+=r'{\fs%d}\h{\r}\N'%gap
    def strip_position(match):
        tags=re.sub(r'\\(?:(?:pos|move|org)\([^)]*\)|an?\d+|r[^\\}]*)','',match[1])
        return '{'+tags+'}' if tags else ''
    for i,c in enumerate(cues):
        if c.is_comment or c.end<=c.start:
            continue
        target=translations.get(i)
        source=re.sub(r'\{([^{}]*)\}',strip_position,c.text) if ass else c.plaintext.replace('\n',r'\N')
        if not mode or not target:
            add(c,source_ms,source,'Upper' if mode==2 and layout==2 and ass else 'Default')
            continue
        translated=target.replace('{','｛').replace('}','｝').replace('\n',r'\N')
        if mode==1:
            add(c,target_ms,translated)
            continue
        if layout==2 and ass:
            add(c,source_ms,source,'Upper')
            add(c,target_ms,translated,'Lower')
            continue
        rows=[(source_ms,source),(target_ms,translated)]
        if layout==1:
            rows.reverse()
        if source_ms==target_ms:
            add(c,source_ms,sep.join(t for _,t in rows))
        else:
            # Segment at each boundary so overlapping rows retain their order.
            edges=sorted({t+d for d,_ in rows for t in (c.start,c.end)})
            for a,b in zip(edges,edges[1:]):
                active=[t for d,t in rows if c.start+d<=a<c.end+d]
                if active and b>0:
                    result.append(sub.SSAEvent(start=max(0,a),end=b,text=sep.join(active)))
    result.events.sort(key=lambda e:e.start)
    return result

"""Optional speech engines; heavy imports are confined to the speech worker."""
from pathlib import Path
import sys, os, re, json, subprocess, struct
from types import SimpleNamespace
import numpy as np

BASE=Path(__file__).resolve().parent
from assets import MANUAL,USER_MODELS
ROOT=(USER_MODELS if MANUAL else (BASE.parent if BASE.name=='ChengYing' else BASE/'dist')/'Models')/'asr'
NAMES={'qwenja':'Qwen3-ASR 1.7B · 日语动画','qwen':'Qwen3-ASR 1.7B',
       'qwen06':'Qwen3-ASR 0.6B','parakeet':'NVIDIA Parakeet 0.6B · 日语',
       'kotoba':'Kotoba-Whisper v2 · 日语','anime':'Anime-Whisper · 日语',
       'reazon':'ReazonSpeech NeMo v2 · 日语','sense':'SenseVoice Small'}
JAPANESE={'qwenja','parakeet','anime','kotoba','reazon'}
WHISPER={'kotoba'}
CPU={'sense','parakeet','reazon'}
LANG={'ja':'Japanese','en':'English','zh':'Chinese','ko':'Korean','fr':'French','de':'German'}

def installed(key):
    if key not in NAMES:return False
    try:
        files=json.loads((BASE/'asr.lock.json').read_text())[key][2]
        if not all((ROOT/key/name).stat().st_size==size for name,(size,_) in files.items()):return False
        if key in WHISPER or key=='anime':return True
        if key.startswith('qwen'):
            return (ROOT/'qwenlib/transformers').is_dir() and (ROOT/'runtime/qwen_asr').is_dir()
        return (ROOT/'runtime'/('crispasr' if key=='reazon' else 'sherpa_onnx')).is_dir()
    except (OSError,ValueError,KeyError):return False

def verify(key):
    from install_asr import valid,lock
    if not installed(key) or not all(valid(ROOT/key/file,*spec) for file,spec in lock[key][2].items()):
        raise ValueError('语音识别模型校验失败 · '+NAMES[key])

class Recognizer:
    def __init__(self,key,device,language):
        self.key=key
        self.language='ja' if key in JAPANESE else language
        self.device='cpu' if key in CPU else device
        folder=ROOT/key
        runtime=ROOT/'runtime'
        sys.path.insert(0,str(runtime))
        if key=='anime':
            from faster_whisper import WhisperModel
            self.model=WhisperModel(str(folder),device=device,local_files_only=True,
                                    compute_type='float16' if device=='cuda' else 'int8')
        elif key in ('sense','parakeet'):
            import sherpa_onnx
            factory=sherpa_onnx.OfflineRecognizer
            opts=dict(model=str(folder/'model.int8.onnx'),tokens=str(folder/'tokens.txt'),num_threads=4)
            self.model=(factory.from_nemo_ctc(**opts) if key=='parakeet' else
                        factory.from_sense_voice(**opts,language=language or 'auto',use_itn=True))
        elif key=='reazon':
            # CrispASR and llama.cpp ship incompatible DLLs with the same names.
            self.worker=subprocess.Popen([sys.executable,'-u',__file__,'--reazon'],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        elif key.startswith('qwen'):
            os.environ['HF_HUB_OFFLINE']='1'
            sys.path[:0]=[str(ROOT/'qwenlib'),str(runtime/'qwen_asr/core')]
            import torch
            from transformers_backend import Qwen3ASRForConditionalGeneration,Qwen3ASRProcessor
            self.dtype=torch.float16 if device=='cuda' else torch.float32
            self.processor=Qwen3ASRProcessor.from_pretrained(str(folder),local_files_only=True)
            self.model=Qwen3ASRForConditionalGeneration.from_pretrained(
                str(folder),local_files_only=True,dtype=self.dtype,attn_implementation='sdpa').to(device).eval()
            messages=[dict(role='system',content=''),dict(role='user',content=[dict(type='audio',audio='')])]
            self.prompt=self.processor.apply_chat_template(messages,add_generation_prompt=True,tokenize=False)
            if self.language:self.prompt+='language '+LANG[self.language]+'<asr_text>'
        else: raise ValueError(key)

    def decode(self,pcm):
        if self.key=='anime':
            segments,_=self.model.transcribe(pcm,language='ja',beam_size=3,
                without_timestamps=True,condition_on_previous_text=False)
            return ''.join(s.text for s in segments).strip()
        if self.key in ('parakeet','sense'):
            stream=self.model.create_stream()
            stream.accept_waveform(16000,pcm)
            self.model.decode_stream(stream)
            return re.sub(r'<\|[^|]*\|>','',stream.result.text).strip()
        if self.key=='reazon':
            self.worker.stdin.write(struct.pack('<I',pcm.nbytes)+pcm.tobytes())
            self.worker.stdin.flush()
            return json.loads(self.worker.stdout.readline())
        import torch
        inputs=self.processor(text=[self.prompt],audio=[pcm],return_tensors='pt',padding=True)
        inputs=inputs.to(self.device).to(self.dtype)
        with torch.inference_mode():
            output=self.model.generate(**inputs,max_new_tokens=128,do_sample=False)
        seq=output.sequences if hasattr(output,'sequences') else output
        raw=self.processor.batch_decode(seq[:,inputs['input_ids'].shape[1]:],skip_special_tokens=True)[0]
        return raw.split('<asr_text>')[-1].strip()

    def transcribe(self,pcm,**kwargs):
        from faster_whisper.vad import get_speech_timestamps
        spans=get_speech_timestamps(pcm,threshold=.32,min_silence_duration_ms=360,
                                    speech_pad_ms=160,max_speech_duration_s=5.5)
        def events():
            for span in spans:
                left,right=span['start'],span['end']
                if right-left<1600: continue
                text=self.decode(np.ascontiguousarray(pcm[left:right],dtype=np.float32))
                if text:yield SimpleNamespace(start=left/16000,end=right/16000,text=text)
        return events(),None

def reazon_worker():
    runtime=ROOT/'runtime'
    sys.path.insert(0,str(runtime))
    if sys.platform=='win32':dll=os.add_dll_directory(str(runtime/'crispasr'))
    from crispasr import Parakeet
    model=Parakeet(str(ROOT/'reazon/reazonspeech-nemo-v2-q8_0.gguf'))
    stream=sys.stdin.buffer
    while header:=stream.read(4):
        size,=struct.unpack('<I',header)
        if not 0<size<=16000*4*15 or size%4:raise ValueError('invalid audio size')
        raw=stream.read(size)
        if len(raw)!=size:return
        print(json.dumps(model.transcribe(np.frombuffer(raw,dtype='<f4'))['text'].strip()),flush=True)

if __name__=='__main__' and sys.argv[1:]==['--reazon']:
    reazon_worker()

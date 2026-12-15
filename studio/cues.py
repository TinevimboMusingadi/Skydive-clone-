import wave,vosk,json,time
from pathlib import Path
rows=[s.strip().split('|') for s in open('script.txt')]
def length(name):
 with wave.open(name) as w:return w.getnframes()/16000
def clip(i,s):return 'voice/%02d%s.wav'%(i,s)
def recognizer():
 vosk.SetLogLevel(-1)
 return vosk.Model('model')
def words(m,i,live=True):
 grammar=[r[1].lower().translate(str.maketrans('','','.,?!')) for r in rows]+['[unk]']
 rec=vosk.KaldiRecognizer(m,16000,json.dumps(grammar))
 with wave.open(clip(i,'q')) as w:
  start=time.monotonic();prefix=''
  while buf:=w.readframes(800):
   if live:time.sleep(max(0,start+w.tell()/16000-time.monotonic()))
   if rec.AcceptWaveform(buf):
    prefix+=json.loads(rec.Result())['text']+' ';s=prefix
   else:s=prefix+json.loads(rec.PartialResult())['partial']
   yield w.tell()/16000,s
  yield w.tell()/16000,prefix+json.loads(rec.FinalResult())['text']
if __name__=='__main__':
 m=recognizer();total=0
 for i,(a,_,__) in enumerate(rows):
  if not all(Path(clip(i,k)).exists() for k in 'qa'):print('missing',i);continue
  dur=sum(length(clip(i,k)) for k in 'qa');total+=dur
  w=list(words(m,i,False));print(i,a,round(dur,1),next((t for t,s in w if a in s.split()),w[-1][1]))
 print(total)

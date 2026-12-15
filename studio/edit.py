from cues import *
import subprocess as sp,numpy as np,sys,os,csv
names=['Photo annotations','Calendar and field notes','Video tracking','Drawing in Inkscape','Desktop speed test']
def ts(t):
 c=round(t*100);return f'0:{c//6000:02}:{c//100%60:02}.{c%100:02}'
def edit(k):
 src=f'raw{k}.mp4'
 end=float(sp.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',src]))
 log,elapsed=json.load(open(f'log{k}.json'));assert len(log)==6
 audio=np.zeros(round(16000*(end+1)))
 def mix(t,i,j):
  with wave.open(clip(i,j)) as w:arr=np.frombuffer(w.readframes(w.getnframes()),'<i2')/32768.
  n=round(t*16000);audio[n:n+len(arr)]+=arr*min(.9/np.abs(arr).max(),.112/np.sqrt(np.mean(arr**2)))
  return len(arr)/16000
 f=open(f'captions{k}.ass','w')
 print("""[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 936
WrapStyle: 0
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, MarginL, MarginR, MarginV, Encoding, Alignment, Outline, Shadow
Style: Text,DejaVu Sans,30,&H00FFFFFF,&H0,&H0,&H0,0,0,0,0,100,100,0,0,1,32,32,0,1,4,0,0
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text""",file=f)
 def put(a,b,msg,x,y,size,col='FFFFFF',align=4,bold=0):
  print('Dialogue: 0,'+ts(a)+','+ts(b)+r',Text,,0,0,0,,{\an'+str(align)+r'\pos('+str(x)+','+str(y)+r')\fs'+str(size)+r'\b'+str(bold)+r'\c&H'+col+'&}'+msg,file=f)
 green='C9FF7C';blue='FFC8BA';grey='E3C5AF'
 put(0,end,'RELAY   /   0'+str(k+1)+'    '+names[k],36,759,26,green,4,1)
 put(0,log[0][1],'AI VOICES     •     LINUX DESKTOP',1240,759,23,grey,6,1)
 put(0,log[0][1],'Ready for voice commands',36,852,34)
 for j,(i,o,t,words,done,app,ans) in enumerate(log):
  a,q,response=rows[i];stop=log[j+1][1] if j<5 else end
  ql=mix(o,i,'q');rl=mix(ans,i,'a')
  put(o,t,'Listening…',1240,759,23,blue,6,1)
  put(t,stop,f'Command {j+1} / 6     •     {round((t-o)*1000):,} ms to dispatch',1240,759,23,grey,6,1)
  for start,finish,name,line,col in [(o,ans,'KORE     /     REQUEST',q,blue),(ans,stop,'CHARON     /     RELAY',response,green)]:
   put(start,finish,name,36,818,22,col,4,1)
   put(start,finish,line,36,874,31)
 f.close()
 with wave.open(f'mix{k}.wav','wb') as w:
  w.setparams((1,2,16000,0,'NONE',''));w.writeframes((audio.clip(-.98,.98)*32767).astype('<i2').tobytes())
 sp.run(['ffmpeg','-y','-v','error','-threads','2','-i',src,'-i',f'mix{k}.wav','-vf',f'pad=1280:936:0:0:color=0x0a1020,drawbox=x=36:y=792:w=1208:h=1:color=0x3d455b:t=fill,ass=captions{k}.ass','-threads','2','-c:v','libx264','-crf','17','-preset','veryfast','-c:a','aac','-b:a','128k','-shortest','-movflags','+faststart',f'part{k}.mp4'],check=True)
 print(k,end,flush=True)
for k in map(int,sys.argv[1:]):edit(k)

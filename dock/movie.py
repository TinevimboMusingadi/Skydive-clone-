"""Mix the synthesized clips at the playback times logged by --record."""
import json,sys,subprocess as sp
from pathlib import Path
import wave
import numpy as np

folder=Path(sys.argv[1])
audio=[]
cues=[]
def ts(sec):
    n=round(100*sec)
    return f'0:{n//6000:02}:{n//100%60:02}.{n%100:02}'
for row in json.loads((folder/'events.json').read_text()):
    if row[1]!='audio':continue
    t,_,file,speaker,msg,speed=row
    raw=sp.check_output(['ffmpeg','-v','error','-i',str(folder/file),'-af',f'atempo={speed}','-ar','24000','-ac','1','-f','s16le','-'])
    samples=np.frombuffer(raw,dtype='<i2')/32768.
    audio.append((round(t*24000),samples))
    if speaker=='Kore':
        end=t+len(samples)/24000
        cues.append(f'Dialogue: 0,{ts(t)},{ts(end)},Input,,0,0,0,,{msg}')
mix=np.zeros(max(t+len(s) for t,s in audio)+24000*20)
for t,s in audio:
    mix[t:t+len(s)]+=s*min(.89/max(.001,max(abs(s))),.124/max(.001,np.sqrt(np.mean(s*s))))
with wave.open(str(folder/'mix.wav'),'wb') as out:
    out.setparams((1,2,24000,0,'NONE',''))
    out.writeframes((np.clip(mix,-.99,.99)*32767).astype('<i2').tobytes())
(folder/'input.ass').write_text("""[Script Info]
ScriptType: v4.00+
PlayResX: 1360
PlayResY: 840
WrapStyle: 0
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Input,DejaVu Sans,22,&H00FFFFFF,&H00FFFFFF,&H002F2338,&H002F2338,0,0,0,0,100,100,0,0,3,7,0,8,62,62,107,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""+'\n'.join(cues))
sp.run(['ffmpeg','-v','error','-y','-i','screen.mp4','-i','mix.wav','-vf','ass=input.ass','-c:v','libx264','-threads','3','-preset','veryfast','-crf','16','-pix_fmt','yuv420p','-c:a','aac','-b:a','128k','-movflags','+faststart','-shortest','Relay-Dock.mp4'],cwd=folder,check=True)

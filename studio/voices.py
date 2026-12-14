import json,base64,wave,os,subprocess,time,io
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from listen import post
def synth(job):
 i,s,line=job;name=f'voice/{i:02}{s}'
 if Path(name+'.wav').exists():return
 for n in range(3):
  try:
   model=['gemini-3.1-flash-tts-preview','gemini-2.5-flash-preview-tts','gemini-3.8-flash-tts'][n]
   r=post('v1beta/models/'+model+':generateContent',{'contents':[{'parts':[{'text':'Speak in a natural, conversational tone. Read just this line: '+line}]}],'generationConfig':{'responseModalities':['AUDIO'],'speechConfig':{'voiceConfig':{'prebuiltVoiceConfig':{'voiceName':'Kore' if s=='q' else 'Charon'}}}}})
   data=base64.b64decode(r['candidates'][0]['content']['parts'][0]['inlineData']['data'])
   args=[] if data[:4]==b'RIFF' else ['-f','s16le','-ar','24000','-ac','1']
   subprocess.run(['ffmpeg','-loglevel','error','-y']+args+['-i','pipe:0','-af','silenceremove=start_periods=1:start_threshold=-48dB,atempo=1.08' if s=='a' else 'silenceremove=start_periods=1:start_threshold=-48dB,atempo=1.03','-ac','1','-ar','16000',name+'.wav'],input=data,check=True)
   print(name,model,flush=True);return
  except Exception as e: print(name,str(e)[:100],flush=True);time.sleep(2+n)
Path('voice').mkdir(exist_ok=True)
jobs=[(i,s,line) for i,row in enumerate(open('script.txt')) for s,line in zip('qa',row.strip().split('|')[1:])]
with ThreadPoolExecutor(3) as pool:list(pool.map(synth,jobs))

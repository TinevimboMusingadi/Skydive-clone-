import json,csv,subprocess as sp,statistics
from pathlib import Path
from cues import rows,length,clip
names=['Photo annotations','Calendar and field notes','Video tracking','Drawing in Inkscape','Desktop speed test']
meta=[';FFMETADATA1','title=Relay | Five desktop demonstrations'];total=0;times=[]
with open('timings.csv','w') as f:
 w=csv.writer(f);w.writerow(['chapter','request','partial_recognition','start_in_chapter_s','dispatch_delay_ms','before_voice_finished','handler_ms','active_window_after_handler'])
 for k in range(5):
  duration=round(1000*float(sp.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',f'part{k}.mp4'])))
  print(names[k],total/1000,duration/1000)
  meta.extend(['[CHAPTER]','TIMEBASE=1/1000',f'START={total}',f'END={total+duration}','title='+names[k]])
  total+=duration
  for i,o,t,txt,done,win,ans in json.load(open(f'log{k}.json'))[0]:
   delay=(t-o)*1000;times.append(delay)
   w.writerow([k+1,rows[i][1],txt,round(o,3),round(delay),t-o<length(clip(i,'q')),round((done-t)*1000),win])
print(len(times),statistics.median(times),min(times),max(times),sum(t<1000 for t in times),total)
Path('chapters.txt').write_text('\n'.join(meta)+'\n')
Path('list.txt').write_text(''.join(f"file 'part{k}.mp4'\n" for k in range(5)))
sp.run(['ffmpeg','-v','error','-y','-f','concat','-safe','0','-i','list.txt','-f','ffmetadata','-i','chapters.txt','-map','0:v','-map','0:a','-map_metadata','1','-map_chapters','1','-c','copy','-movflags','+faststart','../Relay-Studio.mp4'],check=True)

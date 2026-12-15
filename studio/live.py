from toolsx import *
from cues import *
import signal,sys,shutil
chapter=int(sys.argv[1]);home=Path.home();notes=home/'Scouting';notes.mkdir()
file=notes/'Weekend.txt';file.touch()
def type_text(line):
 for c in line:
  k={' ':'space','\n':'Return','-':'minus','.':'period'}.get(c,c.lower())
  key(k,'Shift_L' if c.isupper() else None);sleep(.027)
def act(a):
 global zoom,check
 if a=='photo':launch('display','-resize','1040x590','-geometry','+185+40','lake.jpg')
 elif a=='cabin':
  l.circle(834,540,177,82);l.label('CABIN',843,344,855,498)
 elif a=='mountain':
  l.circle(534,301,142,98,gold);l.label('RIDGE',94,164,459,250,gold)
 elif a=='reflection':
  l.stroke([[220,495],[315,490],[436,489],[534,492],[618,493],[678,490]],pink);l.label('REFLECTION',106,592,406,530,pink)
 elif a=='zoom':
  l.clear();zoom=launch('display','-crop','560x315+640+485','-resize','1024x576!','-geometry','+124+40','lake.jpg');sleep(1.1);l.label('PORCH',246,141,420,350,gold)
 elif a=='clear':l.clear();zoom.terminate()
 elif a=='calendar':launch('gsimplecal')
 elif a=='next':
  launch('gsimplecal','next_month');sleep(.4);l.circle(971,384,32,24);l.label('FRIDAY   /   JAN 1',733,158,970,357)
 elif a=='weekend':
  l.circle(1047,385,31,24,gold);l.circle(592,440,31,24,gold);l.label('SAT   02',1065,257,1055,364,gold);l.label('SUN   03',296,509,565,446,gold)
 elif a=='notes':
  l.clear();launch('gsimplecal');launch('mousepad','--disable-server',str(file))
  for _ in range(50):
   if 'Mousepad' in title():break
   sleep(.06)
  assert 'Mousepad' in title()
  key('F10','Alt_L');sleep(.35)
  check='WEEKEND SCOUT\nJanuary 2 - 3   2027\n\nSATURDAY\n- Find the cabin viewpoint\n- Check the light on the ridge\n\nSUNDAY\n- Photograph the reflection\n'
  type_text(check)
 elif a=='append':
  extra='\nBEFORE LEAVING\n- Pack the tripod\n- Check the weather\n';type_text(extra);check+=extra
 elif a=='save':
  key('s','Control_L');sleep(.55);assert file.read_text().strip()==check.strip()
  shutil.copy(file,'Weekend.txt');launch('thunar','--window',str(notes));sleep(1.1);assert 'Thunar' in title();key('a','Control_L')
 else:
  from more import extra_action
  extra_action(a,l)
def run():
 global l
 m=recognizer();init();l=Layer();move(106,113)
 rec=launch('ffmpeg','-y','-loglevel','error','-f','x11grab','-framerate','20','-video_size','1280x720','-i',os.environ['DISPLAY'],'-c:v','libx264','-threads','2','-preset','ultrafast','-crf','15','-pix_fmt','yuv420p',f'raw{chapter}.mp4')
 start=time.monotonic();log=[]
 def t():return time.monotonic()-start
 try:
  sleep(1.3)
  for i in range(chapter*6,chapter*6+6):
   a,q,ans=rows[i];origin=t();result=None
   for ts,phrase in words(m,i):
    cue={'inkscape':'draw','summary':'summarize'}.get(a,a)
    if cue in phrase.split():
     result=[i,origin,t(),phrase];print(result,flush=True);act(a);break
   if not result:raise ValueError((i,phrase))
   result.extend([t(),title()])
   sleep(max(.1,origin+length(clip(i,'q'))+.28-t()))
   result.append(t());log.append(result)
   sleep(length(clip(i,'a'))+.7)
   snap().resize((640,360)).save(f'view{i}.jpg')
   sleep(max(.35,origin+(12.1 if i==15 else 10.15)-t()))
  sleep(.6)
 finally:
  Path(f'log{chapter}.json').write_text(json.dumps([log,t()]))
  rec.send_signal(signal.SIGINT);rec.wait()
run()

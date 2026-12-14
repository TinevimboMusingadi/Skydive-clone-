from toolsx import *
import threading,sys
from pathlib import Path
mode=Path('mode.txt')
def track():
 dc=display.Display();prev=None;stamp=0
 while True:
  m=mode.read_text().strip()
  if m in ('stop','chart','summary'):return
  img=dc.screen().root.get_image(45,102,1188,470,X.ZPixmap,0xffffffff)
  a=np.frombuffer(img.data,np.uint32).reshape(470,1188)
  y,x=np.where((a[::3,::3]&0xffffff)==0x39ffc3)
  if len(x)>15:
   pos=(int(x.mean()*3)+45,int(y.mean()*3)+102)
   if prev!=pos or time.monotonic()-stamp>.25:
    xtest.fake_input(dc,X.MotionNotify,x=pos[0],y=pos[1]);dc.sync()
    if m=='slow':sleep(.285)
    xtest.fake_input(dc,X.ButtonPress,1);xtest.fake_input(dc,X.ButtonRelease,1);dc.sync()
    prev=pos;stamp=time.monotonic()
  sleep(.008)
def handle(a,l):
 mode.write_text(a)
 if a=='target':
  launch(sys.executable,'track_ui.py',str(mode));threading.Thread(target=track,daemon=True).start()
 if a=='stop':
  sleep(.55);assert Path('tracker.json').exists()

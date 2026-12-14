import subprocess as sp,os,time
from Xlib import X,XK,display
from Xlib.ext import xtest
from PIL import ImageGrab
d=display.Display()
sleep=time.sleep
def launch(*args):
 return sp.Popen(args,env={k:v for k,v in os.environ.items() if k not in ('Gemini','GEMINI_API_KEY')},stdout=sp.DEVNULL,stderr=sp.DEVNULL)
def title():
 try:
  win=d.create_resource_object('window',d.screen().root.get_full_property(d.intern_atom('_NET_ACTIVE_WINDOW'),X.AnyPropertyType).value[0])
  prop=win.get_full_property(d.intern_atom('_NET_WM_NAME'),X.AnyPropertyType)
  return prop.value.decode() if prop else win.get_wm_name() or ''
 except Exception:return ''
def key(k,mod=None):
 def send(k,on):
  code=d.keysym_to_keycode(XK.string_to_keysym(k) if len(k)>1 else ord(k))
  if code:xtest.fake_input(d,X.KeyPress if on else X.KeyRelease,code)
 if mod:send(mod,1)
 send(k,1);send(k,0)
 if mod:send(mod,0)
 d.sync()
def move(x,y):xtest.fake_input(d,X.MotionNotify,x=int(x),y=int(y));d.sync()
def button(b):xtest.fake_input(d,X.ButtonPress if b else X.ButtonRelease,1);d.sync()
def click(x,y):
 move(x,y);sleep(.04);button(True);sleep(.04);button(False)
def snap():return ImageGrab.grab(xdisplay=os.environ['DISPLAY'])
def init():
 launch('xfwm4','--compositor=off');sleep(.6);launch('xfdesktop');sleep(.9)
def ink():
 import shutil
 shutil.copy('blank.svg',os.path.join(os.environ['HOME'],'Summit.svg'))
 launch('inkscape',os.path.join(os.environ['HOME'],'Summit.svg'))
 for _ in range(60):
  if 'Summit' in title():break
  sleep(.1)
 print(title(),flush=True)
 sleep(.5);key('F10','Alt_L');sleep(.35);key('5');sleep(.45)
if __name__=='__main__':
 init();ink();snap().save('ink.png')
import json,math,numpy as np
mint='53ffbf';gold='ffca54';pink='ff839c'
class Layer:
 def __init__(self):
  self.obj=sp.Popen(['/usr/bin/python3','layer.py'],stdin=sp.PIPE,text=True);self.items=[];sleep(.3)
 def update(self):
  print(json.dumps(self.items),file=self.obj.stdin,flush=True)
 def clear(self):self.items=[];self.update();sleep(.09)
 def stroke(self,points,col=mint,style='path',steps=16):
  self.items.append([style,col,[]])
  for i in range(steps):
   self.items[-1][2]=points[:max(1,len(points)*(i+1)//steps)];self.update();sleep(.035)
 def circle(self,x,y,rx,ry,col=mint):
  self.stroke([[x+rx*math.cos(a),y+ry*math.sin(a)] for a in np.linspace(-1.6,4.7,90)],col)
 def label(self,text,x,y,tx,ty,col=mint):
  left=x>tx;u=x if left else x+len(text)*6;v=y+22
  a=math.atan2(ty-v,tx-u)
  self.stroke([[u+(tx-u)*i/12,v+(ty-v)*i/12] for i in range(13)]+[[tx-19*math.cos(a+q),ty-19*math.sin(a+q)] for q in [.55,0,-.55]]+[[tx,ty]],col,steps=9)
  self.items.append(['tag',col,x,y,text]);self.update();sleep(.1)
def glide(a,b,n=14):
 for i in range(1,n+1):
  move(*(u+(v-u)*i/n for u,v in zip(a,b)));sleep(.018)
def poly(points,color):
 key('Escape');key('b');sleep(.16)
 for i,p in enumerate(points+[points[0]]):
  if i:glide(points[i-1],p)
  click(*p);sleep(.09)
 sleep(.15);key('F1');sleep(.25);click(color,716);sleep(.15);key('Escape');move(900,650)
def setup_ink():
 ink()
 im=np.array(snap());y,x=np.where((im[150:660,:,0:3]>248).all(2))
 print('canvas',np.percentile(x,[1,99]),np.percentile(y,[1,99])+150)
 if np.percentile(x,99)<850:key('F12');sleep(.32)
 key('5');sleep(.4);snap().save('paper.png')
def solar():
 key('e');sleep(.16);move(742,205);button(True);glide((742,205),(855,318),25);button(False);sleep(.15);click(713,716);sleep(.15);key('Escape');move(800,680)

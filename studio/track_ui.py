import tkinter as tk,time,random,json,statistics,os,sys
from pathlib import Path
clock=time.monotonic
root=tk.Tk();root.overrideredirect(True);root.geometry('1280x720+0+0')
c=tk.Canvas(root,bg='#0a1020',highlightthickness=0);c.pack(fill='both',expand=True)
mint='#66efc7';grey='#a8b9d1';white='#f4f7ff';purple='#af95ff'
def text(x,y,msg,size,col=white):
 c.create_text(x,y,text=msg,anchor='w',fill=col,font=('DejaVu Sans',size,'bold'))
def box(x,y,w,h):c.create_rectangle(x,y,x+w,y+h,fill='#141f35',outline='#2a3958',width=2)
def tag():text(44,49,'Relay    /    Pixel tracker',23);text(962,49,'X11   •   LOCAL TEST',15,mint)
def metric(x,y,title,value):
 text(x,y,title,14,grey);text(x,y+50,value,27)
def spawn():
 global x,y,last
 while True:
  a,b=random.randrange(95,1184),random.randrange(165,530)
  if not hits or (x-a)**2+(y-b)**2>220**2:break
 x,y=a,b;last=clock()
def hit(e):
 global misses
 if finished:return
 if (e.x-x)**2+(e.y-y)**2<=25**2:
  hits.append((clock()-start,mode,round(1000*(clock()-last),2),x,y));spawn()
 else:misses+=1
def stats():
 return sorted(p[2] for p in hits if p[1]!='slow')
def view():
 global mode,finished,stop
 m=Path(sys.argv[1]).read_text().strip()
 if m not in ('slow','fast','target','stop','chart','summary'):m=mode
 if m!=mode and m in ('stop','chart','summary'):
  if not finished:
   finished=True;stop=clock();Path('tracker.json').write_text(json.dumps(dict(elapsed=stop-start,hits=hits,misses=misses)))
  mode=m;summary();return
 mode=m
 if not finished:
  c.delete('all');tag();box(44,100,1192,475)
  if mode=='slow':
   for h in hits[-6:]:
    if h[1]=='slow':c.create_line(h[3],h[4],x,y,fill='#395774',dash=(8,6),width=2)
  c.create_oval(x-37,y-37,x+37,y+37,outline='#638aaf',width=2)
  c.create_oval(x-25,y-25,x+25,y+25,outline='',fill='#39ffc3')
  metric(48,617,'HITS',str(len(hits)));metric(333,617,'MISSES',str(misses));metric(620,617,'ELAPSED',f'{clock()-start:.1f} s');metric(940,617,'MODE','Paced' if mode=='slow' else 'Fast')
 root.after(16,view)
def summary():
 c.delete('all');tag()
 values=stats()
 text(52,130,{'stop':'Run complete','chart':'Time between targets','summary':'What the numbers mean'}[mode],30)
 if mode=='stop':
  for i,(key,value) in enumerate([('HITS',str(len(hits))),('MISSES',str(misses)),('DURATION',f'{stop-start:.2f} s'),('FAST MEDIAN',f'{statistics.median(values):.1f} ms'),('FAST P95',f'{values[int(.95*len(values))]:.1f} ms'),('PACED HITS',str(sum(p[1]=='slow' for p in hits)))]):
   x=50+i%3*397;y=194+i//3*185;box(x,y,370,159);metric(x+26,y+45,key,value)
  text(52,628,'Intervals start when the next target is assigned.',18,grey)
 elif mode=='chart':
  box(50,200,1180,374);maxv=max(h[2] for h in hits)
  for i in range(5):
   y=529-70*i;c.create_line(167,y,1190,y,fill='#394863');text(65,y,f'{maxv*i/4:.0f} ms',12,grey)
  for t,m,ms,_,_ in hits:
   x=167+1015*t/(stop-start);y=529-280*ms/maxv
   c.create_oval(x-3,y-3,x+3,y+3,fill=purple if m=='slow' else mint,outline='')
  text(165,605,'0 s',14,grey);text(1110,605,f'{stop-start:.1f} s',14,grey);text(408,626,'FAST',16,mint);text(634,626,'PACED',16,purple)
 else:
  for i,(a,b) in enumerate([('01    Sight','A fixed color on a known background.'),('02    Action','Find its center and send a mouse click.'),('03    Scope','No speech, planning or cloud inference in the loop.')]):
   y=195+i*135;box(51,y,1175,114);text(77,y+56,a,21,mint);text(370,y+56,b,19)
  text(55,651,'Real apps add loading time, interpretation and error recovery.',18,grey)
 root.after(70,view)
hits=[];misses=0;finished=False;mode='target';random.seed(734);root.bind('<ButtonPress-1>',hit);start=clock();spawn();view();root.mainloop()

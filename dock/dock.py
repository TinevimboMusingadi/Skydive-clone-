"""Floating Relay tab for a local Excalidraw canvas. Run on Linux/X11."""
import argparse, ctypes as ct, json, math, os, queue, shutil, signal
import subprocess as sp
import tempfile, threading, time, tkinter as tk, wave
from pathlib import Path
import relay

clock=time.monotonic
Q=queue.Queue()
ui=queue.Queue()
def later(fn,*args):ui.put((fn,args))
def run(*args,**kwargs):
    env=os.environ.copy()
    for name in ('Gemini','GEMINI_API_KEY'):env.pop(name,None)
    return sp.Popen(args,env=env,stdout=sp.DEVNULL,stderr=sp.DEVNULL,**kwargs)
def rounded(window,w,h,r=26):
    # X11 shape mask leaves real desktop corners visible without a compositor.
    try:
        x11=ct.CDLL('libX11.so.6');ext=ct.CDLL('libXext.so.6')
        x11.XOpenDisplay.restype=ct.c_void_p
        d=ct.c_void_p(x11.XOpenDisplay(None))
        if not d.value:return
        window.update_idletasks()
        win=int(window.wm_frame(),0)
        rects=(ct.c_short*(h*4))()
        for j in range(h):
            dy=max(0,r-min(j,h-1-j))
            x=round(r-math.sqrt(r*r-dy*dy))
            rects[4*j:4*j+4]=[x,j,w-2*x,1]
        ext.XShapeCombineRectangles(d,ct.c_ulong(win),0,0,0,rects,h,0,0)
        x11.XCloseDisplay(d)
    except (OSError,tk.TclError,ValueError):pass

class Dock:
    def __init__(self,root):
        self.root=root
        root.withdraw();root.overrideredirect(True);root.attributes('-topmost',True)
        self.w=min(750,root.winfo_screenwidth()-32)
        self.y=root.winfo_screenheight()-118
        self.x=(root.winfo_screenwidth()-self.w)//2
        root.geometry(f'{self.w}x88+{self.x}+{self.y}')
        self.bg='#141828';self.mint='#7bf8c9';self.muted='#bbc2d8'
        c=self.canvas=tk.Canvas(root,width=self.w,height=88,highlightthickness=0,bg=self.bg)
        c.pack()
        self.state='Ready';self.msg='Ask me to draw or change something.'
        self.history=[];self.quiet=False;self.mic=None;self.busy=False;self.expanded=False
        self.panel=tk.Toplevel(root);self.panel.withdraw();self.panel.overrideredirect(True)
        self.panel.attributes('-topmost',True);self.panel.configure(bg=self.bg)
        self.entry=tk.Entry(root,bg='#282e44',fg='white',insertbackground='white',relief='flat',font=('DejaVu Sans',13))
        self.entry.bind('<Return>',self.enter)
        self.entry.bind('<Escape>',self.cancel_entry)
        root.bind('<Escape>',lambda e:self.hide())
        c.bind('<Button-1>',self.click)
        root.deiconify();rounded(root,self.w,88)
        self.tick()
    def tick(self):
        while not ui.empty():
            fn,args=ui.get();fn(*args)
        self.root.lift();self.paint();self.root.after(60,self.tick)
    def paint(self):
        c=self.canvas;w=self.w;c.delete('all')
        def txt(x,y,s,n=12,col='white',bold=False):
            return c.create_text(x,y,anchor='w',text=s,fill=col,font=('DejaVu Sans',n,'bold' if bold else 'normal'))
        t=clock()
        for j in range(5):
            h=3+(9+8*math.sin(t*8+j*1.8) if self.state in ['Listening','Speaking'] else 0)
            c.create_line(23+7*j,44-h,23+7*j,44+h,width=4,capstyle='round',fill=self.mint)
        txt(71,23,'RELAY',10,self.mint,True)
        txt(138,23,'·  '+self.state,10,self.muted,True)
        if self.state in ['Preparing voice','Working','Thinking']:
            for j in range(3):
                y=23+3*math.sin(t*10-j*1.5);x=292+j*10
                c.create_oval(x-2,y-2,x+2,y+2,fill=self.mint,outline='')
        item=txt(71,56,self.msg,12)
        if c.bbox(item)[2]>w-202:
            c.itemconfig(item,width=w-278,font=('DejaVu Sans',10))
        for x,s in [(w-183,'T'),(w-108,'×')]:
            txt(x,44,s,17,self.muted,True)
        for y in (37,44,51):c.create_line(w-146,y,w-127,y,width=2,fill=self.muted)
        x=w-49;fill='#ff958c' if self.mic else self.mint
        c.create_oval(x-27,17,x+27,71,fill=fill,outline='')
        if self.mic:c.create_rectangle(x-7,37,x+7,51,fill=self.bg,outline='')
        else:
            c.create_line(x,33,x,44,width=8,fill=self.bg,capstyle='round')
            c.create_arc(x-9,34,x+9,53,start=180,extent=180,style='arc',outline=self.bg,width=2)
            c.create_line(x,53,x,58,width=2,fill=self.bg)
    def set(self,state,msg):
        self.state=state;self.msg=msg[:94]
    def hide(self):
        self.panel.withdraw();self.expanded=False
    def show(self):
        self.hide()
        for child in self.panel.winfo_children():child.destroy()
        self.panel.geometry(f'{self.w}x282+{self.x}+{self.y-292}')
        self.panel.deiconify();self.panel.lift()
        c=tk.Canvas(self.panel,bg=self.bg,height=282,width=self.w,highlightthickness=0);c.pack()
        c.create_text(28,32,text='Recent actions',fill='white',anchor='w',font=('DejaVu Sans',15,'bold'))
        c.create_text(self.w-35,32,text='Text only' if self.quiet else 'Voice highlights',fill=self.mint,anchor='e',font=('DejaVu Sans',12))
        for i,(a,msg) in enumerate(self.history[-5:]):
            y=80+i*40
            c.create_text(28,y,text=a.upper(),fill=self.mint,anchor='w',font=('DejaVu Sans',10,'bold'))
            c.create_text(145,y,text=msg[:61],fill='white',anchor='w',font=('DejaVu Sans',11))
        def toggle(e):
            if e.y<58 and e.x>self.w-190:self.quiet=not self.quiet;self.show()
            else:self.hide()
        c.bind('<Button-1>',toggle);rounded(self.panel,self.w,282)
        self.expanded=True
    def click(self,e):
        pos=self.w-e.x
        if pos<82:self.record()
        elif pos<125:self.root.destroy()
        elif pos<164 or pos>205:self.hide() if self.expanded else self.show()
        elif not self.busy and self.mic is None:
            self.hide();self.entry.place(x=67,y=35,width=self.w-272,height=39);self.entry.focus_force()
    def cancel_entry(self,e):
        self.entry.delete(0,'end');self.entry.place_forget()
    def enter(self,e):
        value=self.entry.get().strip();self.entry.delete(0,'end');self.entry.place_forget()
        if value and not self.busy:self.submit(value,None)
    def record(self):
        if self.busy:return
        self.hide()
        if self.mic:
            self.mic.send_signal(signal.SIGINT);return
        self.entry.place_forget()
        path=Path(tmp.name)/'mic.wav'
        self.mic=run('ffmpeg','-nostdin','-y','-f','pulse','-i','default','-t','20','-ar','16000','-ac','1',str(path))
        self.set('Listening','Tap stop when you finish. Up to 20 seconds.')
        def poll():
            if self.mic.poll() is None:self.root.after(100,poll);return
            self.mic=None
            if path.exists() and path.stat().st_size>1500:self.submit('',path.read_bytes())
            else:self.set('No microphone','Check PulseAudio or press T to type.')
            path.unlink(missing_ok=True)
        poll()
    def submit(self,text,wav):
        self.busy=True;self.hide();Q.put((text,wav))
    def done(self):self.busy=False
    def finish(self,a,msg):
        self.history.append((a,msg));self.set('Text only' if self.quiet else 'Done',msg)
        if a=='history':self.show()

def task(text='',wav=None):
    later(bar.hide);later(bar.set,'Thinking','Reading the request and the current drawing…')
    t=clock()
    p=relay.plan(text,wav)
    a=p['action'];phrase=p['transcript'] or text
    print(a,phrase,flush=True)
    later(bar.set,'Working',phrase)
    if a=='mute':bar.quiet=True
    if a=='unmute':bar.quiet=False
    msg=p['reply']
    if a in ('flow','connect','branch','edit','note','save'):
        msg=relay.apply(p)
        if a=='save':msg='Saved  ·  '+msg
    elapsed=clock()-t
    print('ACK',round(elapsed,2),msg,flush=True)
    later(bar.finish,a,msg)
    if demo:events.append([clock()-start,'action',a,msg,elapsed])
    if a in ('answer','clarify') and not bar.quiet:
        later(bar.set,'Preparing voice',msg)
        try:
            raw=relay.speech(msg)
            path=Path(tmp.name)/'reply.wav' if not demo else demo/f'reply{len(events)}.wav'
            path.write_bytes(raw)
            later(bar.set,'Speaking',msg)
            if demo:play(path,'Charon',msg,1.1)
            else:run('ffplay','-nodisp','-autoexit','-af','atempo=1.1',str(path)).wait()
        except Exception as e:print('speech unavailable',type(e).__name__)
        later(bar.set,'Your turn',msg)
    return a

def interactive():
    while True:
        text,wav=Q.get()
        try:task(text,wav)
        except Exception as e:
            later(bar.set,'Try again',str(e)[:79] if type(e)==ValueError else 'Check the canvas and Gemini connection.')
        finally:later(bar.done)

def play(path,who,line,rate=1):
    with wave.open(str(path),'rb') as f:dur=f.getnframes()/f.getframerate()/rate
    events.append([clock()-start,'audio',path.relative_to(demo).as_posix(),who,line,rate])
    time.sleep(dur)

def film():
    global start
    rec=run('ffmpeg','-loglevel','error','-y','-f','x11grab','-framerate','24','-video_size',
        f'{width}x{height}','-i',os.environ['DISPLAY'],'-threads','3','-preset','ultrafast','-crf','15','-pix_fmt','yuv420p',str(demo/'screen.mp4'))
    start=clock()
    try:
        time.sleep(1)
        for n,line in enumerate((demo/'script.txt').read_text().splitlines()):
            phrase=line.split('|')[1];path=demo/'voice'/f'{n:02}q.wav'
            later(bar.hide);later(bar.set,'Listening','Kore  ·  Recorded voice input')
            play(path,'Kore',phrase)
            a=task(wav=path.read_bytes())
            time.sleep(3.4 if a=='history' else 1.75)
        time.sleep(1.5)
    finally:
        (demo/'events.json').write_text(json.dumps(events,indent=2))
        rec.send_signal(signal.SIGINT);rec.wait()
        later(root.quit)

def worker():
    if not relay.ready.wait(25):
        later(bar.set,'Offline','Could not open Excalidraw. Check the app build.')
        if demo:later(root.quit)
        return
    if demo:film()
    else:interactive()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--record',type=Path,help='Replay prepared WAV requests on an isolated X11 display')
    demo=parser.parse_args().record
    if not (relay.ROOT/'dist/index.html').exists():raise SystemExit('Run npm ci and npm run build first.')
    tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    events=[]
    server,url=relay.serve()
    root=tk.Tk()
    width,height=root.winfo_screenwidth(),root.winfo_screenheight()
    browser=run('chromium','--no-first-run','--disable-gpu','--user-data-dir='+tmp.name,'--window-size='+str(width)+','+str(height),'--window-position=0,0','--app='+url)
    bar=Dock(root);bar.busy=bool(demo)
    threading.Thread(target=worker,daemon=True).start()
    try:root.mainloop()
    finally:
        if bar.mic:bar.mic.terminate()
        server.shutdown()
        if demo:browser.terminate();browser.wait()
        else:browser.wait()
        tmp.cleanup()

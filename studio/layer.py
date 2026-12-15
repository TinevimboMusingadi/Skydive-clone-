import gi,cairo,sys,json,math
gi.__path__.append("bridge/usr/lib/python3/dist-packages/gi");gi.require_foreign("cairo")
gi.require_version('Gtk','3.0')
from gi.repository import Gtk,Gdk,GLib
w=Gtk.Window(type=Gtk.WindowType.POPUP);w.set_default_size(1280,720);w.move(0,0);w.set_keep_above(True);w.set_app_paintable(True)
surface=None
def draw(w,c):
 if surface:c.set_source_surface(surface);c.paint()
 return True
w.connect('draw',draw);w.realize();w.input_shape_combine_region(cairo.Region());w.shape_combine_region(cairo.Region());w.show()
def tick(fd,cond):
 global surface
 line=sys.stdin.readline()
 if not line:Gtk.main_quit();return False
 surface=cairo.ImageSurface(cairo.FORMAT_ARGB32,1280,720);c=cairo.Context(surface)
 c.set_line_join(cairo.LINE_JOIN_ROUND);c.set_line_cap(cairo.LINE_CAP_ROUND)
 for shape in json.loads(line):
  typ,col,*args=shape
  rgb=tuple(int(col[i:i+2],16)/255 for i in [0,2,4])
  if typ=='tag':
   x,y,msg=args;c.select_font_face('DejaVu Sans',0,1);c.set_font_size(21);width=c.text_extents(msg).width+38
   c.set_source_rgb(.04,.075,.14);c.rectangle(x,y,width,46);c.fill();c.set_source_rgb(*rgb);c.rectangle(x,y,5,46);c.fill();c.move_to(x+18,y+30);c.show_text(msg)
  else:
   pts=args[0];c.move_to(*pts[0])
   for p in pts[1:]:c.line_to(*p)
   if typ=='dash':c.set_dash([10,10])
   c.set_source_rgb(.02,.055,.11);c.set_line_width(8);c.stroke_preserve();c.set_source_rgb(*rgb);c.set_line_width(4);c.stroke();c.set_dash([])
 reg=Gdk.cairo_region_create_from_surface(surface);w.shape_combine_region(reg);w.get_window().raise_();w.queue_draw()
 return True
GLib.io_add_watch(sys.stdin,GLib.IO_IN,tick);Gtk.main()

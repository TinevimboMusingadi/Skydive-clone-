from toolsx import *
from pathlib import Path
import shutil
paths=[]
def outline(l,col):
 from scipy.ndimage import label
 from scipy.spatial import ConvexHull
 im=np.array(snap()).astype(np.int16)
 r,g,b=im.transpose(2,0,1)
 mask=(r>125)&(r-g>74)&(r-b>50)
 regions,n=label(mask);y,x=np.where(regions==np.argmax(np.bincount(regions.ravel())[1:])+1)
 assert len(x)>400
 points=np.column_stack((x,y));pts=points[ConvexHull(points).vertices];mid=pts.mean(0);pts=(pts-mid)*1.08+mid
 path=pts.tolist()+[pts[0].tolist()];paths.append(path)
 area=int(len(x));print('red pixels',area,flush=True)
 l.stroke(path,col,steps=27)
 l.label(f'{area:,} RED PIXELS',848,144,int(x.max()),int(y.mean()),col)
def extra_action(a,l):
 if a=='video':launch('ffplay','-loglevel','quiet','-an','-loop','0','-window_title','Flower study','-x','1088','-y','612','-left','96','-top','38','flower.mp4')
 elif a=='pause':
  assert 'Flower' in title();key('p');sleep(.35);l.label('PAUSED',174,122,340,246)
 elif a=='outline':l.clear();outline(l,mint)
 elif a=='resume':l.clear();key('p')
 elif a=='freeze':key('p');sleep(.36);outline(l,gold)
 elif a=='compare':
  l.stroke(paths[0],mint,'dash');l.label('FIRST FRAME',125,220,*paths[0][0],mint)
  snap().save('Comparison.png')
 elif a=='inkscape':setup_ink()
 elif a=='peak':poly([(266,555),(547,222),(828,555)],514)
 elif a=='second':poly([(520,555),(770,362),(979,555)],475)
 elif a=='snow':poly([(464,320),(547,222),(630,320),(581,301),(548,338),(516,304)],345)
 elif a=='sun':
  solar();key('s','Control_L');sleep(.55);shutil.copy(Path.home()/'Summit.svg','Summit.svg')
 elif a=='label':
  l.circle(798,261,75,75,gold);l.label('SUN',928,185,854,224,gold)
  l.label('SNOW',215,212,520,286);l.label('PEN',55,310,15,369,pink);l.label('ELLIPSE',47,150,16,238,gold);l.label('RIDGE',879,595,750,479);snap().save('Labels.png')
 else:
  from tracker import handle
  handle(a,l)

from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
r=Path(__file__).resolve().parents[1];out=r/'locales/en-media/source/_static/manual'
font=ImageFont.truetype('C:/Windows/Fonts/arialbd.ttf',23)
# Coordinates refer to the 1280 x 900 English capture.
labels={
'vioTab':[('Start / stop VIO',(380,280),(170,320)),('Device pose',(790,205),(1100,220)),('Trajectory',(760,420),(840,500)),('Camera preview',(800,720),(530,710))],
'imaging':[('Depth estimation',(420,390),(280,416)),('IMU monitoring',(740,575),(170,800)),('Camera preview',(800,720),(530,710))],
'flightTab':[('Setup steps',(340,500),(110,260)),('Find controller',(660,275),(310,315)),('Connection status',(330,735),(120,760))],
'buttonTab':[('Settings categories',(620,220),(370,240)),('Device address',(920,340),(500,350)),('Change address',(920,460),(510,460)),('Save settings',(690,690),(310,605))],
'mountTab':[('Mount parameters',(370,295),(205,350)),('3D preview',(700,320),(800,500)),('Save configuration',(760,760),(1100,650))],
'recordTab':[('Filter source',(800,235),(800,298)),('Storage status',(750,410),(270,390)),('Recording list',(700,610),(480,560))],
'calibrationTab':[('Device calibration',(510,220),(175,220)),('Calibration wizard',(380,400),(200,430)),('Calibration target',(970,390),(850,470)),('Capture status',(980,760),(850,848))],
'updateTab':[('Version and status',(680,260),(380,270)),('Choose package',(720,625),(220,673)),('Upload and verify',(720,710),(220,735))]}
for name,rows in labels.items():
 im=Image.open(out/f'page-{name}.png').convert('RGB');d=ImageDraw.Draw(im)
 for title,(x,y),(tx,ty) in rows:
  w=int(d.textlength(title,font=font))+32;h=50
  # A leader connects the closest box edge to its control.
  sx=max(x,min(tx,x+w));sy=max(y,min(ty,y+h));d.line([(sx,sy),(tx,ty)],fill='#397d63',width=2);d.ellipse((tx-4,ty-4,tx+4,ty+4),fill='#397d63',outline='white',width=1)
  d.rounded_rectangle((x,y,x+w,y+h),radius=9,fill='white',outline='#aabbb3',width=2);d.text((x+16,y+12),title,font=font,fill='#293039')
 im.save(out/f'page-{name}-annotated.png')
# Retain the reviewed device drawing and arrow geometry; replace only text regions.
im=Image.open(r/'source/_static/manual/tf-insertion.png').convert('RGB');d=ImageDraw.Draw(im);f=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',22)
for box,pos,text,color in [((730,295,930,333),(735,303),'Contacts face up','#956b19'),((60,468,170,503),(65,474),'TF card slot','#52665b'),((667,508,900,548),(670,516),'Insert straight','#2563b5')]:
 d.rectangle(box,fill='white');d.text(pos,text,font=f,fill=color)
im.save(out/'tf-insertion.png')
im=Image.open(r/'source/_static/manual/serial-pin-order.png').convert('RGB');d=ImageDraw.Draw(im)
for box,pos,text,size,color in [((15,5,830,55),(26,15),'Device back view · Top to bottom: 6 → 1',23,'#243b33'),((15,350,830,384),(27,357),'Orientation: TF card slot on the left; 6-pin connector on the right.',18,'#243b33'),((15,385,830,425),(27,391),'View from the device rear, not the cable-side view of the plug.',15,'#62766a')]:
 d.rectangle(box,fill='white');d.text(pos,text,font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',size),fill=color)
im.save(out/'serial-pin-order.png')
print('Rendered 10 English annotated illustrations')

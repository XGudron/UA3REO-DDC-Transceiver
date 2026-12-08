"""Analogue SSTV line formats. Each duration in the table is in milliseconds."""
from dataclasses import dataclass
from functools import cached_property

@dataclass(frozen=True)
class Mode:
    label: str
    code: int
    width: int
    height: int
    steps: tuple
    header: str = 'vis'
    stride: int = 1
    fields: int = 1
    black: int = 1500
    white: int = 2300
    avt: int = -1
    prefix: str = ''

    @cached_property
    def period(self):
        return sum(dt for _,dt in self.steps)

    @cached_property
    def anchor(self):
        pos=0.
        for ch,dt in self.steps:
            if ch=='sync':
                return pos,dt
            pos+=dt

    @property
    def sync(self):
        return 1900 if self.header=='nvis' else 1200

    def raster(self,y):
        field_height=self.height//self.fields
        return y%field_height*self.fields+y//field_height

    @property
    def wire(self):
        if self.header=='vis':
            return self.code | (self.code.bit_count()%2 << 7)
        return self.code

MODES={}
def add(name,code,w,h,steps,key=None,**options):
    key=str(code) if key is None else key
    assert key not in MODES
    MODES[key]=Mode(name,code,w,h,tuple(steps),**options)

def separated(seq,scan,sync,gap):
    steps=[('sync',sync),('black',gap)]
    for ch in seq:
        steps.extend([(ch,scan),('black',gap)])
    return steps

for n,code,h,scan in [(1,44,256,146.432),(2,40,256,73.216),(3,36,128,146.432),(4,32,128,73.216)]:
    add(f'Martin M{n}',code,320,h,separated('GBR',scan,4.862,.572))
for n,code,h,scan in [('S1',60,256,138.24),('S2',56,256,88.064),('S3',52,128,138.24),
                      ('S4',48,128,88.064),('DX',76,256,345.6),('DX2',80,256,172.8)]:
    add('Scottie '+n,code,320,h,[('black',1.5),('G',scan),('black',1.5),('B',scan),
        ('sync',9),('black',1.5),('R',scan)],prefix='scottie')
for n,code,w,h,pix in [(50,93,320,256,.286),(90,99,320,256,.532),(120,95,640,496,.19),
        (160,98,512,400,.382),(180,96,640,496,.286),(240,97,640,496,.382),(290,94,800,616,.286)]:
    add(f'PD{n}',code,w,h,[('sync',20),('black',2.08)]+[(s,w*pix) for s in ('Y','Cr','Cb','Y2')],stride=2)
for n,code,w,h,sync,porch,scan,sep,gap in [(12,0,160,120,6,2,60,1.5,.5),
        (24,4,160,120,6,2,92,3,1),(36,8,320,240,9,3,88,4.5,1.5),(72,12,320,240,9,3,138,4.5,1.5)]:
    steps=[('sync',sync),('black',porch),('Y',scan)]
    if n in (12,36):
        steps.extend([('parity',sep),('mid',gap),('alternate',scan/2)])
    else:
        steps.extend([('black',sep),('mid',gap),('Cr',scan/2),('white',sep),('mid',gap),('Cb',scan/2)])
    add(f'Robot {n} Color',code,w,h,steps)
def bw(name,code,w,h,sync,scan):
    for i,c in [(1,'Y'),(0,'monoR'),(2,'monoB')]:
        suffix='' if c=='Y' else ' ('+c[-1]+')'
        add(name+' B/W'+suffix,code+i,w,h,[('sync',sync),(c,scan)])
for n,base,w,h,sync,scan in [(8,1,160,120,7,59.9),(12,5,160,120,7,93),
                             (24,9,320,240,7,93),(36,13,320,240,12,138)]:
    bw(f'Robot {n}',base,w,h,sync,scan)
for n,code,clock in [(3,113,4800),(5,114,3200),(7,115,2400)]:
    unit=1000/clock
    add(f'Pasokon P{n}',code,640,496,separated('RGB',640*unit,25*unit,5*unit))
for n,code,h,sync,scan in [(30,51,128,5.5006,78.128),(60,59,256,5.5006,78.128),
        (120,63,256,5.52248,156.5),(180,55,256,5.5437,235)]:
    add(f'Wraase SC2-{n}',code,320,h,[('sync',sync),('black',.5)]+[(s,scan) for s in 'RGB'])
for n,vis,w,h,scan in [(24,16,128,128,54),(48,20,256,128,108),('48Q',24,128,256,54),(96,28,256,256,108)]:
    add(f'Wraase SC1-{n} Color',vis,w,h,[('sync',6),('G',scan),('sync',6),('B',scan),
        ('sync',5),('white',1),('R',scan)])
for n,base,w,h,scan in [(8,17,128,128,55),(16,21,256,128,115),('16Q',25,128,256,55),(32,29,256,256,115)]:
    bw(f'Wraase SC1-{n}',base,w,h,5,scan)
for n,code,scan in [(73,0x2523,140),(115,0x2923,223),(140,0x2a23,270),(175,0x2c23,340),
                    ('73-N',2,140),('110-N',4,212),('140-N',5,270)]:
    add(f'MP{n}',code,320,256,[('sync',9),('black',1)]+[(c,scan) for c in ('Y','Cr','Cb','Y2')],
        key=f'mp{n}',header='nvis' if code<64 else 'vis16',stride=2,black=2044 if code<64 else 1500)
for name,code,scan in [('MR73',0x4523,138),('MR90',0x4623,171),('MR115',0x4923,220),
        ('MR140',0x4a23,269),('MR175',0x4c23,337),('ML180',0x8523,176.5),
        ('ML240',0x8623,236.5),('ML280',0x8923,277.5),('ML320',0x8a23,317.5)]:
    w,h=(640,496) if name.startswith('ML') else (320,256)
    add(name,code,w,h,[('sync',9),('black',1),('Y',scan),('last',.1),('Cr',scan/2),
        ('last',.1),('Cb',scan/2),('last',.1)],header='vis16')
for n,code,scan in [(110,20,143),(140,21,180),(180,22,232)]:
    add(f'MC{n}-N',code,320,256,[('sync',8),('black',.5)]+[(s,scan) for s in 'RGB'],
        key=f'mc{n}',header='nvis',black=2044)
for n,base,w,h,scan,ident in [(24,64,128,120,62.5,2),(90,68,256,240,125,5),
        (94,72,320,200,156.25,3),(188,76,320,400,156.25,3),('125 B/W',80,320,400,312.5,3)]:
    for variant,suffix in enumerate(['',' Narrow',' QRM',' Narrow QRM']):
        narrow=variant%2
        add(f'AVT {n}{suffix}',base+variant,w,h,[(s,scan) for s in ('Y' if base==80 else 'RGB')],
            key=f'avt{base+variant}',avt=ident,fields=2 if variant>=2 else 1,
            black=1700 if narrow else 1500,white=2100 if narrow else 2300)
for name,vis,source in [('TV-1',104,'55'),('TV-2',105,'44')]:
    add('MSCAN '+name,vis,320,256,MODES[source].steps,fields=4)
add('SP-17 B/W',125,128,256,[('sync',5),('Y',62)])
add('FAX480',85,512,480,[('sync',5.12),('Y',262.144)],prefix='fax')
for n,dt in [('7.2',60),('8',1000/15)]:
    add(f'Classic {n} s B/W',-1,120,120,[('sync',5),('Y',dt-5)],key='bw'+n,header='none')

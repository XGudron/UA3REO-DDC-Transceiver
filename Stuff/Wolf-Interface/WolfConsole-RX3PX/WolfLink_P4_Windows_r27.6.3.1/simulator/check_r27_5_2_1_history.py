"""Pure-data and actual Qt method logic (doubles); not native window rendering."""
from pathlib import Path
import sys, tempfile, ast
from types import SimpleNamespace as NS
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'windows'))
from logbook import Logbook,field,normalize_contact_text,display_qso
assert normalize_contact_text('vLADIMIR nIKOLAEV')=='Vladimir Nikolaev'
assert normalize_contact_text('новомосковск тУЛЬСКАЯ обл.')=='Новомосковск Тульская Обл.'
assert normalize_contact_text('АННА-МАРИЯ')=='Анна-Мария'
assert normalize_contact_text('  new york  ')=='  New York  '
with tempfile.TemporaryDirectory() as td:
 p=Path(td)/'history.adi'
 def q(call,day,clock,**kw):
  d=dict(CALL=call,QSO_DATE=day,TIME_ON=clock,FREQ='7.100',MODE='SSB');d.update(kw)
  return ' '.join(field(k,v) for k,v in d.items())+' <EOR>\n'
 p.write_text(q('K1ABC','20261208','090000',NAME='vladiMIR',QTH='bOSTON')+q('K1ABC/P','20261209','090000',NAME='WRONG')+q('K1ABC','20261208','0901',RST_SENT='59',RST_RCVD='57',SUBMODE='LSB')+q('K1ABC','99999999','0100',NAME='INVALID DATE')+''.join(q('K1ABC','20250101',f'{i//60:02d}{i%60:02d}',NAME='OLD',GRIDSQUARE='FN42') for i in range(220)))
 count,values,rows=Logbook(p).contact_details('K1ABC');assert count==223 and len(rows)==223
 assert rows[0]['TIME_ON']=='0901' and rows[1]['TIME_ON']=='090000' and rows[-1]['QSO_DATE']=='99999999'
 assert values=={'GRIDSQUARE':'FN42','NAME':'vladiMIR','QTH':'bOSTON'}
 assert display_qso(rows[0])[4:7]==['LSB','59','57']
 assert Logbook(p).contact_details('K1ABC/P')[0]==1 and Logbook(p).contact_details('K1AB')[0]==0
 assert Logbook(p).contact_history('K1ABC')==(count,values)
 print('PASS: all exact 223 records, latest UTC and 4-digit time, invalid date last, suffix isolation, contact values')
 # Exercise actual position calculation and pagination method without Qt.
 tree=ast.parse((root/'windows/extra_settings.py').read_text());qso=next(x for x in tree.body if isinstance(x,ast.ClassDef) and x.name=='QsoHistory')
 def method(name):return next(x for x in qso.body if isinstance(x,ast.FunctionDef) and x.name==name)
 funcs=[x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name in ('history_position','normalize_contact_edit')]+[method(x) for x in ('render','populate','reset','dismiss','reopen')]
 class Rect:
  def __init__(self,x,y,w,h):self.x=x;self.y=y;self.w=w;self.h=h
  def left(self):return self.x
  def right(self):return self.x+self.w-1
  def top(self):return self.y
  def bottom(self):return self.y+self.h-1
  def height(self):return self.h
 class Box:
  def __init__(self,text=''):self.val=text;self.pos=len(text);self.enabled=True
  def setText(self,v):self.val=v
  def text(self):return self.val
  def setEnabled(self,b):self.enabled=b
  def cursorPosition(self):return self.pos
  def setCursorPosition(self,p):self.pos=p
  def blockSignals(self,v):return False
  def hide(self):pass
 class Table:
  def setUpdatesEnabled(self,b):pass
  def setRowCount(self,n):self.n=n;self.cells={}
  def setItem(self,i,j,v):self.cells[i,j]=v
  def setRowHeight(self,i,h):assert h>=36
 class Item(Box):
  def setToolTip(self,t):self.tooltip=t
 env=dict(QPoint=lambda x,y:(x,y),normalize_contact_text=normalize_contact_text,display_qso=display_qso,QTableWidgetItem=Item,tr=lambda x:x)
 exec(compile(ast.Module(body=funcs,type_ignores=[]),'history_methods','exec'),env)
 pos=env['history_position'];screen=Rect(0,0,1800,1000)
 assert pos(Rect(100,50,900,800),screen,424,380)==(1008,50)
 assert pos(Rect(850,850,900,130),screen,424,380)==(418,620)
 assert pos(Rect(30,40,1750,900),screen,424,380) is None
 assert pos(Rect(-1820,40,800,600),Rect(-1920,0,1920,1080),424,380)==(-1012,40)
 assert pos(Rect(100,0,200,100),Rect(0,0,800,300),424,380) is None
 b=Box('vladimir');b.pos=4;env['normalize_contact_edit'](b,b.text());assert b.val=='Vladimir' and b.pos==4
 class Panel:
  PAGE=100
  def place(self):self.placed=True
  def hide(self):pass
 for n in ('render','populate','reset','dismiss','reopen'):setattr(Panel,n,env[n])
 h=Panel();h.title=Box();h.latest=Box();h.table=Table();h.prev=Box();h.next=Box();h.pagenote=Box();h.tool=Box()
 h.populate('K1ABC',rows);assert h.requested and h.placed and h.table.n==100 and '08.12.2026 09:01:00 UTC' in h.latest.text()
 assert h.table.cells[0,3].text()=='59/57' and not h.prev.enabled and h.next.enabled
 h.render(2);assert h.table.n==23 and h.prev.enabled and not h.next.enabled and h.pagenote.text()=='201–223 / 223'
 h.reopen();assert not h.requested;h.reopen();assert h.requested;h.reset();assert not h.requested and not h.rows and h.table.n==0
 print('PASS: actual geometry logic right/left/dock/multi-monitor, capitalization/cursor, pagination, close/reopen/reset')
if len(sys.argv)>1:
 count,values,rows=Logbook(sys.argv[1]).contact_details('UA3PI');print('Real ADIF: UA3PI',count,'matches; latest',display_qso(rows[0])[:5] if rows else 'none')
 assert count==len(rows)

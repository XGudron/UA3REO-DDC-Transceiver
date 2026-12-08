"""Qt control plane and paced PCM transmission; one radio lease for all FT8 tones."""
from language import tr
import collections,json,threading,time,os
from pathlib import Path
from PySide6.QtCore import QObject,QTimer,Qt
from worked import DailyIndex,queued_keys,utc_day,band_of,first_day,repeat_months
from repeat_dialog import confirm_repeat
from ft8_session import Sequencer,parse_message
from ft8_codec import mix
from qso_spots import spot_index
from logbook import station_profile,Logbook,DEFAULT_PATH,record
class FT8Control(QObject):
    def __init__(self,window):
        super().__init__(window);self.w=window;self.seq=None;self.context=None
        self.index=DailyIndex();self.index_at=0;self.protocol="FT8";self.period=15
        self.plan=[];self.target=None;self.prepared=None;self.worker=None;self.generation=0
        self.cancel_after=set();self.last_published=None
        self.results=collections.deque(maxlen=8);self.cancel_tx=threading.Event();self.sending=False
        self.rx_pending=None;self.keyed=False;self.ack=False;self.lastslot=-1;self.notice=tr('FT8: приём');self.pending_logs=[]
        support=Path(os.environ.get('LOCALAPPDATA',str(Path.home()))) if os.name=='nt' else Path.home()/'Library/Application Support'
        self.spool=support/'WolfLinkP4/pending_qso.json' 
        try:
            data=json.loads(self.spool.read_text())
            if isinstance(data,list):self.pending_logs=[s for s in data if isinstance(s,str) and len(s)<32768 and s.isascii()][:100]
        except (OSError,ValueError):pass
        if self.pending_logs:QTimer.singleShot(500,self.flush_logs)
        self.timer=QTimer(self);self.timer.setTimerType(Qt.TimerType.PreciseTimer);self.timer.timeout.connect(self.tick);self.timer.start(20)
        self.last_tick=(time.time(),time.monotonic());self.last_stop_reason='';self.recovery_at=None;self.recovery_count=0;self.last_fault='';self.ack_id=9000000;self.log_worker=None;self.log_results=collections.deque();self.spool_dirty=False
    def radio(self, allow_stale=False):
        w=self.w;s=w.state
        if not w.ready or not w.audio or not w.audio.token or len(s)<10 or (not allow_stale and time.monotonic()-w.laststate>1.5) or not s[8] or not s[9] or s[0] not in (0,1):return None
        if s[3+s[0]] not in (9,10) or s[7]!=0:return None
        context=(s[0],s[1+s[0]],s[3+s[0]])
        return w.ft_context(context) if hasattr(w,"ft_context") else context
    def history(self,context,now):
        day=utc_day(now);band=band_of(context[1])
        mode=self.w.protocol if getattr(self.w,'protocol','') in ('FT4','FT2') else 'FT8'
        path=self.w.prefs.value('log_path',str(DEFAULT_PATH))
        since=first_day(day,repeat_months(self.w.prefs))
        if repeat_months(self.w.prefs) and not band:
            raise ValueError(tr("Диапазон не определён: проверка повторов невозможна"))
        saved=self.index.load(path,day,since)
        if saved is None:return day,band,mode,None
        keys=saved|queued_keys(self.pending_logs,day,since)
        return day,band,mode,{call for date,b,m,call in keys if b==band and m==mode}

    def refresh_history(self):
        if not self.seq or not self.context:return
        try:day,_,_,calls=self.history(self.context,time.time())
        except (OSError,ValueError) as exc:
            self.notice=str(exc);day=utc_day(time.time());calls=None
        self.seq.update_worked(day,calls)

    def configure(self):
        p=self.w.prefs
        context=self.radio()
        if context is None:raise ValueError(tr('Нужны связь с WOLF, ES8311, DIGU/DIGL и выключенный SPLIT'))
        self.protocol=self.w.protocol if getattr(self.w,"protocol","") in ("FT4","FT2") else "FT8"
        self.period={"FT2":3.75,"FT4":7.5,"FT8":15}[self.protocol]
        self.seq=Sequencer(str(p.value('ft_call','')).strip().upper(),str(p.value('ft_grid','')).strip().upper(),int(p.value('ft_streams',1)),int(p.value('ft_retries',6)),period=self.period,tx_hz=int(p.value('ft_tx_hz',1500)) if int(p.value('ft_tx_fixed',0)) else None,direct_extra=int(p.value('ft_direct_extra',3)))
        self.context=context;self.spot_labels={};self.spot_at=0;self.recovery_at=None;self.recovery_count=0;self.refresh_history()
    def start(self,row=None,auto=False):
        if getattr(self.w,"restore_busy",False):raise ValueError(tr("Восстановление VFO: дождитесь подтверждения RX"))
        if hasattr(self.w,"vfo_memory"):self.w.vfo_memory.operator()
        if not self.keyed and (self.w.state[5:7]!=[0,0] or self.w.held or self.w.front.owner is not None):
            raise ValueError(tr('Дождитесь приёма'))
        created=self.seq is None
        if created:self.configure()
        self.last_stop_reason=''
        if self.radio()!=self.context:raise ValueError(tr('Частота изменилась; остановите FT8 и выберите свежую строку'))
        try:
            if row:
                call=self.seq.request(row,time.time())
                self.notice=(tr('В очереди: {call}') if call in self.seq.manual_queue else tr('Вызов {call}: ожидание интервала TX')).format(call=call)
            elif auto:
                self.seq.auto=True;self.seq.allow_direct=True
                self.seq.ingest(self.w.ftrows,time.time())
                self.notice=tr('AUTO CQ: случайный выбор свежих CQ')
        except ValueError:
            if created:self.seq=self.context=None
            raise
    def action(self,op,row_id=''):
        try:
            if op=='stop':self.stop(tr('FT8 остановлен'));return
            if op=='cancel_call':self.cancel_contact(row_id);return
            if op=='auto_drain':
                if self.seq:
                    self.seq.auto=False;self.seq.allow_direct=False;self.notice=tr('AUTO CQ: новые вызовы отключены');self.log_stop(self.notice)
                self.publish();return
            if op=='auto':
                if self.seq and self.seq.auto:self.stop(tr('AUTO CQ выключен'));return
                self.start(auto=True)
            elif op=='reply':
                row=next((r for r in self.w.ftrows if r['id']==row_id),None)
                if row is None:raise ValueError(tr('Строка декодирования больше не доступна'))
                ctx=self.radio();parsed=parse_message(row['message'])
                if not ctx or not parsed:raise ValueError(tr('Выберите свежую строку в режиме приёма'))
                call=parsed[1];day,band,mode,worked=self.history(ctx,time.time())
                if worked is None:
                    self.pending_manual=(row_id,ctx);self.notice=tr('Проверка журнала');self.publish();return
                self.pending_manual=None
                known_contact=self.seq and call in self.seq.contacts and self.seq.contacts[call].first_tx
                if call in worked and not known_contact:
                    if repeat_months(self.w.prefs):
                        raise ValueError(tr('Повтор запрещён настройками FT8/FT4: {call} · {band} · {mode}').format(call=call,band=band,mode=mode))
                    if getattr(self,'confirming',False):return
                    self.confirming=True
                    try:accept=confirm_repeat(self.w,call,band,mode)
                    finally:self.confirming=False
                    if not accept:self.notice=tr('Повторный вызов отменён');self.publish();return
                    if self.radio()!=ctx or row not in self.w.ftrows:raise ValueError(tr('Частота или режим изменились'))
                self.start(row=row)
        except (ValueError,TypeError,OSError) as e:self.notice=str(e);self.w.note.setText(self.notice)
        self.publish()
    def cancel_contact(self,call):
        # A mixed waveform is immutable once the radio has been keyed. Never
        # truncate other stations' messages or restart a waveform mid-slot.
        call=str(call).upper()
        pending=getattr(self,'pending_manual',None)
        if pending:
            row=next((r for r in self.w.ftrows if r['id']==pending[0]),None)
            parsed=parse_message(row['message']) if row else None
            if parsed and parsed[1]==call:self.pending_manual=None
        seq=self.seq
        if seq and (call in seq.contacts or call in seq.manual_queue):
            seq.cancelled.add(call)
            seq.manual_queue.pop(call,None)
            if self.keyed and any(p['call']==call for p in self.plan):
                self.cancel_after.add(call)
                self.notice=tr('Остановка после текущего интервала TX: ')+call
            else:
                seq.contacts.pop(call,None)
                if any(p['call']==call for p in self.plan):
                    # Reject any stale mix result. Other calls retain their
                    # stages and retry counts; allow replan if there is time.
                    target=self.target
                    self.generation+=1;self.prepared=None;self.target=None;self.plan=[]
                    if target is not None and time.time()<target*self.period-.35:
                        self.lastslot=min(self.lastslot,target-1)
                self.notice=tr('Вызов остановлен: ')+call
                if not seq.auto and not seq.contacts and not seq.manual_queue and not self.keyed:
                    self.seq=None;self.context=None
        elif pending and self.pending_manual is None:
            if seq:seq.cancelled.add(call)
            self.notice=tr('Вызов остановлен: ')+call
        self.publish()

    def ingest(self,rows):
        if self.seq and self.radio()==self.context:
            self.refresh_history();self.seq.ingest(rows,time.time());self.publish()
    def acknowledged(self,num,status,message):
        if num==self.ack_id and self.keyed:
            if status>=400:self.stop('FT8: '+message)
            else:self.ack=True
    def log_stop(self,message):
        self.last_stop_reason=message
        health=getattr(self.w,'health',None)
        if health:health.event(f'{self.protocol} / AUTO CQ: {message}')
    def stop(self,message=None):
        active=bool(self.seq or self.keyed or self.sending or getattr(self,'pending_manual',None))
        if message is None:message=tr('FT8 остановлен')
        # The older translated stop strings use FT8 as a generic prefix.
        if self.protocol in ('FT4','FT2') and message.startswith('FT8'):
            message=self.protocol+message[3:]
        if not active and getattr(self,'last_stop_reason',''):
            # Repeated watchdog/release calls must not erase the first cause.
            return
        if active:self.log_stop(message)
        self.recovery_at=None;self.pending_manual=None;self.cancel_after.clear();self.generation+=1;self.cancel_tx.set();self.unkey();self.rx_pending=None;self.seq=None;self.context=None;self.plan=[];self.target=None;self.prepared=None;self.notice=message;self.publish()
    def critical(self, now=None):
        # Never construct/destroy a heavy dialog during PCM or pre-key.
        if not self.seq:return False
        if self.keyed or self.sending or self.rx_pending is not None:return True
        now=time.time() if now is None else now
        phase=now%self.period
        return phase<1.0 or phase>self.period-1.6
    def recover_slot(self, message):
        # A failed slot is NOT a completed transmission. Keep auto armed only
        # for the same live radio context, require a new RX snapshot, never
        # resume automatically after disconnect/retune or repeated failure.
        if not self.seq or not self.seq.auto or not self.w.ready or self.radio(allow_stale=True)!=self.context or self.w.front.owner is not None or self.w.state[6]!=0 or self.recovery_count>=2:
            self.stop(message);return
        self.recovery_count+=1;self.last_fault=message
        if getattr(self.w,'health',None):self.w.health.event(f'{self.protocol} / AUTO CQ: interval aborted, waiting for RX: {message}')
        self.cancel_tx.set();self.generation+=1
        self.lastslot=max(self.lastslot,int(time.time()//self.period))
        self.unkey()
        for call in self.cancel_after:self.seq.contacts.pop(call,None)
        self.cancel_after.clear();self.plan=[];self.target=self.prepared=None
        self.recovery_at=time.monotonic();self.rx_pending=self.recovery_at
        self.notice=message+tr(' · AUTO CQ: ожидание безопасного RX');self.publish()
    def unkey(self):
        if self.keyed or self.sending:
            self.w.send('RX');self.rx_pending=time.monotonic();self.w.held=False
            if self.w.audio:self.w.audio.held=False;self.w.audio.digital=False
        self.keyed=self.sending=False;self.ack=False
    def contact_cards(self):
        active={p['call']:p for p in self.plan} if self.sending else {}
        cards=[]
        if self.seq:
            cards=[dict(call=q.call,hz=q.hz,stage=q.stage,retries=q.repeats,limit=self.seq.retries,
                        sent=q.sent,received=q.received,grid=q.grid,tx=q.call in active,started=bool(q.first_tx),
                        message=active.get(q.call,{}).get('message',''),additional=q.additional,stopping=q.call in getattr(self,'cancel_after',set()))
                   for q in self.seq.contacts.values()]
            cards.extend(dict(call=c,hz=round(r['hz']),stage='queued',retries=0,limit=self.seq.retries,tx=False) for c,r in self.seq.manual_queue.items())
        pending=getattr(self,'pending_manual',None)
        if pending:
            row=next((r for r in self.w.ftrows if r['id']==pending[0]),None)
            parsed=parse_message(row['message']) if row else None
            if parsed and not any(q['call']==parsed[1] for q in cards):
                cards.append(dict(call=parsed[1],hz=round(row['hz']),stage='checking',retries=0,
                                  limit=int(self.w.prefs.value('ft_retries',6)),tx=False))
        if cards and hasattr(self,'w'):
            sources=getattr(self,'spot_labels',{})
            for q in cards:q['sources']=sources.get(q['call'],[])
        return sorted(cards,key=lambda q:(not q['tx'],q['stage'] in ('queued','checking')))
    def refresh_spots(self):
        # Cached feed rows only, at most once per second; no network request.
        ctx=self.context
        w=self.w
        if not ctx or not self.seq or not hasattr(w,'station_feeds'):self.spot_labels={};return
        data=getattr(w.station_feeds,'cached_rows',[])
        dx=w.dxcluster
        age=int(w.prefs.value('dx_age',1800));now=time.time()
        if dx.enabled:data=data+[s for s in dx.spots.values() if 0<=now-s['utc']<=age]
        sk=w.skimmers
        if sk.config and sk.config[0]:
            label='PSKReporter' if sk.config[1]<2 else 'RBN'
            data=data+[dict(s,source=label) for s in sk.payload()['spots']]
        calls=set(self.seq.contacts)|set(self.seq.manual_queue)
        self.spot_labels=spot_index((s for s in data if str(s.get('call','')).strip().upper() in calls),ctx[1])
    def publish(self,force=False):
        if not hasattr(self.w,'front'):return
        raw=json.dumps(dict(auto=bool(self.seq and self.seq.auto),active=bool(self.seq),tx=self.sending,notice=self.notice.replace("FT8",self.w.protocol) if getattr(self.w,"protocol","") in ("FT4","FT2") else self.notice,contacts=self.contact_cards(),direct=bool(self.seq and getattr(self.seq,'direct_limit',0) and getattr(self.seq,'allow_direct',False)),pending_logs=len(self.pending_logs)),ensure_ascii=False)
        if force or raw!=getattr(self,'last_published',None):
            self.last_published=raw;self.w.front.ftInfo.emit(raw)
    def prepare(self,plan,slot):
        generation=self.generation;self.target=slot;self.plan=plan;self.prepared=None;amplitude=float(self.w.prefs.value('ft_level',70))/100
        def work():
            try:self.results.append(('prepared',generation,slot,mix(plan,amplitude,self.protocol)))
            except Exception as e:self.results.append(('error',generation,slot,str(e)))
        self.worker=threading.Thread(target=work,daemon=True);self.worker.start()
    def transmit(self,slot,pcm):
        audio=self.w.audio;cancel=self.cancel_tx=threading.Event();generation=self.generation
        start_wall=slot*self.period+(.25 if self.protocol=="FT2" else .5);start_mono=time.monotonic()+start_wall-time.time();self.sending=True
        def work():
            try:
                while time.monotonic()<start_mono-.005:
                    if cancel.is_set():return
                    audio.send_digital(bytes(160))
                    if cancel.wait(min(.005,max(0,start_mono-time.monotonic()))):return
                count=(len(pcm)+159)//160
                for index in range(count):
                    due=start_mono+index*.005
                    if cancel.wait(max(0,due-time.monotonic())):return
                    if time.monotonic()-due>.080:
                        self.results.append(('late_pcm',generation,slot,f'PCM late={(time.monotonic()-due)*1000:.1f} ms (>80 ms)'));return
                    audio.send_digital(pcm[index*160:(index+1)*160].ljust(160,b'\0'))
                if not cancel.wait(max(0,start_mono+count*.005+.025-time.monotonic())):self.results.append(('sent',generation,slot,start_wall))
            except Exception as e:self.results.append(('error',generation,slot,str(e)))
        self.worker=threading.Thread(target=work,daemon=True);self.worker.start()
    def log_completed(self,completed,start):
        for q in completed:
            freq=self.context[1]+(q.hz if self.context[2]==10 else -q.hz)
            self.pending_logs.append(record(q.call,self.seq.call,q.grid,self.seq.grid,q.first_tx or start,time.time(),freq,q.sent,q.received,mode=self.protocol,profile=station_profile(self.w.prefs)))
        if completed:self.flush_logs()
    @staticmethod
    def write_spool(path,entries):
        path.parent.mkdir(parents=True,exist_ok=True);temporary=path.with_suffix('.tmp')
        temporary.write_text(json.dumps(entries),encoding='utf-8');temporary.replace(path)
    def flush_logs(self):
        # All disk writes including the advisory lock and fsync happen away
        # from Qt. The outstanding snapshot stays in the repeat guard until
        # the worker reports completion. A failed spool never loses the QSO.
        if self.log_worker is not None or (not self.pending_logs and not self.spool_dirty):return
        entries=tuple(self.pending_logs);path=self.spool
        log=Logbook(self.w.prefs.value('log_path',str(DEFAULT_PATH)))
        def work():
            done=0;error=None
            try:
                self.write_spool(path,entries)
                for entry in entries:
                    log.append(entry,lock_timeout=.5);done+=1
                self.write_spool(path,entries[done:])
            except Exception as exc:error=str(exc)
            self.log_results.append((entries,done,error))
        self.log_worker=threading.Thread(target=work,daemon=True,name='WolfLink-ADIF');self.log_worker.start()
    def poll_logs(self):
        if not self.log_results:return
        entries,done,error=self.log_results.popleft();self.log_worker=None
        # Pending is append-only while the snapshot is being committed.
        if tuple(self.pending_logs[:done])==entries[:done]:del self.pending_logs[:done]
        if error is not None:
            self.spool_dirty=True
            was_auto=bool(self.seq and (self.seq.auto or self.seq.allow_direct))
            if self.seq:self.seq.auto=False;self.seq.allow_direct=False
            self.notice=tr('Ошибка ADIF; AUTO CQ выключен, запись ожидает повтора: ')+error
            if was_auto:self.log_stop(self.notice)
            self.publish();return
        self.spool_dirty=False
        if self.pending_logs:self.flush_logs()
        self.publish()
    def close_logs(self):
        # Called only after radio release. Bound waiting during close. If an
        # OS write is hung, leave the durable initial spool for next launch.
        worker=self.log_worker
        if worker:worker.join(.6);self.poll_logs()
        if self.log_worker is None and self.pending_logs:
            self.flush_logs()
            if self.log_worker:self.log_worker.join(.6);self.poll_logs()
    def tick(self):
        now=time.time();mono=time.monotonic();wall,steady=self.last_tick;self.last_tick=now,mono
        self.poll_logs()
        if self.seq and mono-steady>.120 and getattr(self.w,'health',None):
            self.w.health.event(f'{self.protocol} timer gap={(mono-steady)*1000:.0f} ms; keyed={int(self.keyed)}; sending={int(self.sending)}')
        pending=getattr(self,'pending_manual',None)
        if pending and self.index.future and self.index.future.done():
            self.pending_manual=None
            if self.radio()==pending[1]:self.action('reply',pending[0])
        if mono>=self.index_at:
            self.index_at=mono+.45
            try:
                ctx=self.radio()
                if self.seq:self.refresh_history()
                elif ctx:self.history(ctx,now)
            except (OSError,ValueError) as exc:self.notice=str(exc)
        if self.seq and (abs((now-wall)-(mono-steady))>.25 or mono-steady>2):
            self.stop(tr('FT8 остановлен: сон или скачок часов')+f' (tick={mono-steady:.3f}s, wall_delta={now-wall:.3f}s)')
        while self.results:
            kind,gen,slot,value=self.results.popleft()
            if gen!=self.generation:continue
            if kind=='late_pcm':self.recover_slot('FT8: '+str(value));continue
            if kind=='error':self.stop('FT8: '+str(value));continue
            if kind=='prepared':self.prepared=value
            elif kind=='sent' and self.seq:
                if not self.keyed or not self.sending or not self.w.held or self.radio()!=self.context or self.w.state[5]!=1:
                    self.recover_slot(tr('FT8: передача прервана')+' (no current TX confirmation at end)');continue
                completed=self.seq.transmitted(self.plan,value);self.unkey();self.recovery_count=0
                for call in self.cancel_after:self.seq.contacts.pop(call,None)
                self.cancel_after.clear()
                self.notice=tr('Завершено QSO: ')+', '.join(q.call for q in completed) if completed else tr('FT8: ожидание ответа')
                self.log_completed(completed,value);self.target=None;self.prepared=None;self.plan=[]
                if not self.seq.auto and not self.seq.contacts and not self.seq.manual_queue:self.seq=None
                self.publish()
        if not self.seq:return
        if self.radio()!=self.context:
            age=mono-getattr(self.w,'laststate',0)
            if self.radio(allow_stale=True)==self.context and age>1.5 and age<3.0 and self.seq.auto:
                if self.recovery_at is None:self.recover_slot(f'FT8: STATE stale {age:.3f}s')
                return
            self.stop(tr('FT8 остановлен: частота, режим или связь изменились')+f' (STATE age={age:.3f}s)');return
        if self.recovery_at is not None:
            if mono-self.recovery_at>3.0:self.stop(tr('FT8: WOLF не подтвердил возврат RX'));return
            if self.w.laststate<=self.recovery_at or self.w.state[5:7]!=[0,0]:return
            self.rx_pending=None;self.recovery_at=None
            self.notice=tr('AUTO CQ: связь восстановлена, ожидание следующего интервала')
            if getattr(self.w,'health',None):self.w.health.event(self.notice)
            self.publish()
        if not self.critical(now) and mono>=getattr(self,'spot_at',0):
            self.spot_at=mono+1;self.refresh_spots();self.publish()
        if self.w.front.owner is not None:self.stop(tr('FT8 остановлен: ручное управление'));return
        if self.rx_pending is not None:
            # RX is asynchronous. Wait for a newer STATE instead of cancelling
            # the QSO on a delayed TX snapshot from our own last transmission.
            if self.w.laststate>self.rx_pending and self.w.state[5:7]==[0,0]:self.rx_pending=None
            elif mono-self.rx_pending>2.2:self.stop(tr('FT8: WOLF не подтвердил возврат RX'));return
            else:return
        if not self.keyed and self.w.state[5:7]!=[0,0]:self.stop(tr('FT8 остановлен: внешняя передача'));return
        slot=int(now//self.period);nextslot=slot+1 if now%self.period>self.period-(.45 if self.protocol=="FT2" else 1) else slot
        if self.target is None and nextslot>self.lastslot:
            if self.protocol=="FT2" and getattr(self.w,"decoder",None):
                decoder=self.w.decoder
                if decoder.results or (decoder.worker and decoder.worker.is_alive()):return
            plan=self.seq.plan(nextslot,now)
            if self.seq.events:
                self.notice=' · '.join(self.seq.events)
                self.seq.events.clear()
                self.publish()
            if not self.seq.auto and not self.seq.contacts and not self.seq.manual_queue:
                self.stop(getattr(self,'last_stop_reason','') or self.notice)
                return
            if plan:
                self.lastslot=nextslot
                if now>nextslot*self.period+.05:self.notice=tr('Пропущен поздний интервал FT8');return
                self.prepare(plan,nextslot)
        if self.target is None:return
        target=self.target;elapsed=now-target*self.period
        if not self.keyed and elapsed>=-.20:
            self.refresh_history()
            def excluded(item):
                call=item['call'];q=self.seq.contacts.get(call)
                if q and q.first_tx:return False
                if q and q.manual and not repeat_months(self.w.prefs):return False
                return not self.seq.index_ready or call in self.seq.already_worked
            if any(excluded(item) for item in self.plan):
                if self.seq.index_ready and repeat_months(self.w.prefs):
                    for item in self.plan:
                        if excluded(item):self.seq.contacts.pop(item['call'],None)
                    self.notice=tr('Повтор запрещён настройками FT8/FT4')
                    self.publish()
                self.generation+=1;self.target=self.prepared=None;self.plan=[]
                return
            if elapsed>.10 or self.prepared is None:
                if elapsed>.10:self.target=None;self.prepared=None;self.notice=tr('Пропущен интервал: подготовка не успела');self.generation+=1
                return
            self.keyed=True;self.key_at=time.monotonic();self.ack=False;self.w.held=True;self.w.audio.digital=True;self.w.audio.held=True
            self.w.audio.queue.clear();self.ack_id=9000001 if self.ack_id==9000000 else 9100001 if self.ack_id==9000001 or self.ack_id>=9199999 else self.ack_id+1;self.w.send(f'OP {self.ack_id} voice ')
        if self.keyed and not self.sending:
            if mono-getattr(self,'zero_at',0)>.04:
                try:self.w.audio.send_digital(bytes(160));self.zero_at=mono
                except OSError:self.stop(tr('FT8: ошибка UDP'));return
            if elapsed>(.19 if self.protocol=="FT2" else .42):self.recover_slot(tr('FT8: WOLF не подтвердил TX вовремя'));return
            if self.ack and self.w.state[5]==1 and self.w.laststate>self.key_at:self.transmit(target,self.prepared);self.notice='TX: '+' | '.join(p['message'] for p in self.plan);self.publish()
        if self.sending and (elapsed>self.period-(.45 if self.protocol=="FT2" else 1.5) or not self.w.held or self.w.state[5]!=1):self.recover_slot(tr('FT8: передача прервана')+f' (elapsed={elapsed:.3f}, held={self.w.held}, TX={self.w.state[5]})')

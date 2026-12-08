"""Isolate all RtMidi/CoreMIDI calls in a child process (no Qt, no radio).
A native abort or hang must never take down the desktop process.
"""
import json
import os
import queue
import sys
import threading
import time


def main():
    # Windowed PyInstaller may leave sys.stdout/sys.stdin unset; QProcess supplies fds.
    output = os.fdopen(os.dup(1), 'w', encoding='utf-8', buffering=1)
    incoming = queue.Queue()
    def send(**data):
        output.write(json.dumps(data, ensure_ascii=True) + '\n')
    def read():
        try:
            with os.fdopen(os.dup(0), 'r', encoding='utf-8') as stream:
                for line in stream:
                    try: incoming.put(json.loads(line))
                    except ValueError: pass
        finally: incoming.put({'op':'quit'})
    threading.Thread(target=read, daemon=True).start()
    backend = None
    try:
        import rtmidi
        backend = rtmidi.MidiIn(queue_size_limit=2048)
        selected = ''; generation = -1; port = None; names = []; next_scan = 0.; heartbeat = 0.
        while True:
            now = time.monotonic()
            while True:
                try: cmd = incoming.get_nowait()
                except queue.Empty: break
                if cmd.get('op') == 'quit': return 0
                if cmd.get('op') == 'select':
                    if port is not None: backend.close_port()
                    port = None; selected = str(cmd.get('source','')); generation = int(cmd['generation']); next_scan = 0.
                    # Discard any queued events left by the old port.
                    for _ in range(2048):
                        if not backend.get_message(): break
                elif cmd.get('op') == 'refresh': next_scan = 0.
            if now >= next_scan:
                raw = backend.get_ports()
                names = [name if raw.count(name)==1 else f'{name} [{raw[:i+1].count(name)}]' for i,name in enumerate(raw)]
                index = names.index(selected) if selected and selected in names else None
                if port is not None and (index != port or not backend.is_port_open()):
                    backend.close_port(); port = None
                    send(kind='lost', generation=generation)
                if port is None and index is not None:
                    backend.open_port(index); port = index
                send(kind='ports', names=names, opened=port is not None, generation=generation)
                next_scan = now + .6
            if port is not None:
                batch = []
                for _ in range(128):
                    item = backend.get_message()
                    if not item: break
                    batch.append(list(item[0]))
                if batch: send(kind='events', events=batch, generation=generation)
            if now >= heartbeat:
                send(kind='heartbeat'); heartbeat = now + .25
            time.sleep(.01)
    except (Exception, KeyboardInterrupt) as exc:
        try: send(kind='error', message=str(exc))
        except OSError: pass
        return 1
    finally:
        if backend is not None:
            try: backend.close_port()
            except Exception: pass


if __name__ == '__main__':
    sys.exit(main())

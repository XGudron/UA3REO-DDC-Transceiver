#!/usr/bin/env python3
"""Bench test only: disconnect Wolf; connect a 3.3V USB-UART adapter to P4."""
import argparse, getpass, time, serial
p=argparse.ArgumentParser();p.add_argument('port');p.add_argument('--join',action='store_true');p.add_argument('--tcp-host');p.add_argument('--tcp-port',type=int,default=8080);p.add_argument('--refresh-count',type=int,default=0);p.add_argument('--refresh-interval',type=float,default=60);a=p.parse_args()

def quoted(s):return '"'+s.replace('\\','\\\\').replace('"','\\"')+'"'
with serial.Serial(a.port,115200,timeout=.1) as s:
    def collect(token,seconds=4):
        data=bytearray(); end=time.monotonic()+seconds
        while time.monotonic()<end:
            data.extend(s.read(s.in_waiting or 1))
            if token in data:break
        if token not in data:raise RuntimeError('Expected '+repr(token)+', got '+repr(bytes(data[-500:])))
        return bytes(data)
    def at(cmd,token=b'OK\r\n',timeout=4,display=True):
        s.write(cmd.encode()+b'\r\n');s.flush();d=collect(token,timeout)
        if display:print(d.decode(errors='replace'))
        return d
    s.reset_input_buffer();at('AT');at('ATE0');gmr=at('AT+GMR');assert b'SDK version:2.2.2-dev(38a443e)\r\n' in gmr and b'Version ESP_ATMod:0.5.2\r\n' in gmr,repr(gmr);at('AT+UART_CUR=921600,8,1,0,0');s.baudrate=921600;time.sleep(.4);at('AT');at('AT+CWMODE=1',timeout=20);at('AT+CWAUTOCONN=0');at('AT+CWDHCP=1,1');at('AT+CIPMUX=1');at('AT+CIPSERVERMAXCONN=3');at('AT+CIPDNS_CUR=1,"8.8.8.8","77.88.8.8"');at('AT+CIPDNS_CUR?');at('AT+CWHOSTNAME="TRX-Wolf"');at('AT+CIPSNTPCFG=1,0,"pool.ntp.org","0.nettime.pool.ntp.org"');at('AT+CWLAP',timeout=25)
    if a.join or a.tcp_host or a.refresh_count:
        ssid=input('SSID: ');pwd=getpass.getpass('Wi-Fi password: ')
        at('AT+CWJAP_CUR='+quoted(ssid)+','+quoted(pwd),timeout=30,display=False);at('AT+CIPSTA_CUR?');at('AT+CIPSTATUS');at('AT+CIPDOMAIN="pool.ntp.org"',timeout=25)
    if a.tcp_host:
        at(f'AT+CIPSTART=0,"TCP",{quoted(a.tcp_host)},{a.tcp_port},10',timeout=30)
        body=b'hello\x00\r\n\xff';at(f'AT+CIPSEND=0,{len(body)}',b'> ');s.write(body);s.flush();data=collect(body,10)
        if b'SEND OK' not in data or b'+IPD,0,' not in data:raise RuntimeError(repr(data))
        print('PASS: binary TCP echo and +IPD');at('AT+CIPCLOSE=0')
    for i in range(a.refresh_count):
        time.sleep(a.refresh_interval)
        result=at('AT+CWLAP',timeout=25)
        count=result.count(b'+CWLAP:(')
        if count==0:raise RuntimeError('Refresh returned no APs: '+repr(result[-500:]))
        print(f'Refresh {i+1}/{a.refresh_count}: {count} networks')
        at('AT+CIPSTA_CUR?');at('AT+CIPSTATUS')
    at('AT+UART_CUR=115200,8,1,0,0');s.baudrate=115200;time.sleep(.4);at('AT');print('PASS: bench smoke test')

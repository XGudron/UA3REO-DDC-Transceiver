#include "../WolfP4_AT/AtBridge.cpp"
#include <cassert>
#include <iostream>
std::string cmd(const char* x){WolfUART.tx.clear();handle(wolf::parse(x));while(job){runNetJob(job.get());jobTick();}return WolfUART.tx;}
void elapsed(unsigned ms){fakeMs+=ms;wifiTick();scanTick();}
int main(){
 setup();assert(cmd("AT+CWMODE=1")=="\r\nOK\r\n");cmd("AT+CWAUTOCONN=0");cmd("AT+CIPMUX=1");
 cmd("AT+CIPDNS_CUR=1,\"8.8.8.8\",\"77.88.8.8\"");
 cmd("AT+CWJAP_CUR=\"home\",\"secret\"");elapsed(301);WiFi.state=3;gotIpSeq.fetch_add(1);elapsed(1);assert(online&&recoverAllowed&&!WiFi.autoR);
 assert(cmd("AT+CWAUTOCONN?")=="+CWAUTOCONN:0\r\n\r\nOK\r\n");
 assert(cmd("AT+CIPSTART=0,\"TCP\",\"example.com\",80,10")=="0,CONNECT\r\n\r\nOK\r\n");assert(links[0].tcp->keepOptions==4);
 const std::string scan="+CWLAP:(4,Test,-40,00:11:22:33:44:55,6,0,0,0,0,0,0)\n\r\nOK\r\n";
 // Repeat with a live link for a simulated hour, including after 5/10 minutes.
 for(int i=0;i<60;i++){elapsed(60000);assert(cmd("AT+CWLAP").empty());assert(scanning);scanTick();assert(WolfUART.tx==scan);assert(!scanning&&links[0].active()&&online);}
 assert(scanSuccesses==60&&WiFi.scanStops==0);
 // Start failure -> explicit radio stop -> retry -> success; no intermediate ERROR.
 WiFi.scanStart=WIFI_SCAN_FAILED;assert(cmd("AT+CWLAP").empty());assert(scanRetry&&WiFi.scanStops==1);WiFi.scanStart=WIFI_SCAN_RUNNING;elapsed(WOLF_SCAN_RETRY_MS);assert(scanning&&!scanRetry);scanTick();assert(WolfUART.tx==scan);
 // Missing scan event / never completes -> radio stop -> retry -> success.
 WiFi.scanResult=WIFI_SCAN_RUNNING;cmd("AT+CWLAP");elapsed(WOLF_SCAN_TIMEOUT_MS);assert(scanRetry&&WiFi.scanStops==2);elapsed(WOLF_SCAN_RETRY_MS);WiFi.scanResult=1;scanTick();assert(WolfUART.tx==scan);
 // Two failed starts end with exactly one ERROR, next refresh remains available.
 WiFi.scanStart=WIFI_SCAN_FAILED;cmd("AT+CWLAP");elapsed(WOLF_SCAN_RETRY_MS);assert(!scanning&&WolfUART.tx=="\r\nERROR\r\n");assert(scanFailures==1);WiFi.scanStart=-1;cmd("AT+CWLAP");scanTick();assert(WolfUART.tx==scan);
 // Empty scan retries once, returns honest empty OK if still empty.
 WiFi.scanResult=0;cmd("AT+CWLAP");scanTick();assert(scanRetry);elapsed(WOLF_SCAN_RETRY_MS);scanTick();assert(!scanning&&WolfUART.tx=="\r\nOK\r\n");WiFi.scanResult=1;
 // Legacy auth mask and field mask; original strict RSSI comparison.
 cmd("AT+CWLAPOPT=1,7,-90,16");cmd("AT+CWLAP");scanTick();assert(WolfUART.tx=="+CWLAP:(4,Test,-40)\n\r\nOK\r\n");cmd("AT+CWLAPOPT=0,2047,-100,65535");
 // DNS fallback in the current request, and restore previous DNS if both fail.
 WiFi.retryDns=true;assert(cmd("AT+CIPSTART=1,\"TCP\",\"fallback.test\",80")=="1,CONNECT\r\n\r\nOK\r\n");assert(WiFi.d1==IPAddress(8,8,8,8));assert(cmd("AT+CIPSTART=2,\"TCP\",\"bad.invalid\",80")=="DNS Fail\r\n\r\nERROR\r\nCLOSED\r\n");assert(WiFi.d1==IPAddress(192,168,0,1));
 // Transient loss during refresh does not close a live socket.
 cmd("AT+CWLAP");WiFi.state=6;wifiTick();WiFi.state=3;gotIpSeq.fetch_add(1);scanTick();wifiTick();assert(online&&links[0].active());
 // Actual loss closes sockets, retry is separate from auto-connect at boot.
 WiFi.state=6;WolfUART.tx.clear();wifiTick();assert(online);elapsed(WOLF_LOSS_GRACE_MS);assert(!online&&!links[0].active()&&!links[1].active());assert(WolfUART.tx.find("WIFI DISCONNECT")!=std::string::npos);elapsed(5000);assert(recovering&&WiFi.reconnectCalls==1);
 // Refresh takes priority over an in-progress recovery; resumes after scan.
 cmd("AT+CWLAP");assert(scanRetry&&!recovering);elapsed(WOLF_SCAN_RETRY_MS);scanTick();assert(WolfUART.tx==scan);elapsed(5000);assert(recovering&&WiFi.reconnectCalls==2);WiFi.state=3;gotIpSeq.fetch_add(1);elapsed(1);assert(online&&!recovering&&recoverAllowed);
 // Explicit disconnect disables all future attempts.
 cmd("AT+CWQAP");elapsed(1001);elapsed(1001);elapsed(60000);assert(!recoverAllowed&&!recovering&&WiFi.reconnectCalls==2);
 // millis wraparound scan timeout.
 fakeMs=0xffffff00u;WiFi.scanResult=-1;cmd("AT+CWLAP");elapsed(WOLF_SCAN_TIMEOUT_MS);assert(scanRetry);elapsed(WOLF_SCAN_RETRY_MS);WiFi.scanResult=1;scanTick();assert(WolfUART.tx==scan);
 const int legacy[]={7,5,2,4,8};for(int a=0;a<5;a++)assert(wolf::legacyAuth(a)==legacy[a]);
 std::cout<<"PASS: 60 repeated scans (simulated hour), open TCP, start failure, timeout, retry, repeated failure, empty results, legacy filter, DNS fallback, Wi-Fi recovery, explicit disconnect, millis wraparound\n";
}

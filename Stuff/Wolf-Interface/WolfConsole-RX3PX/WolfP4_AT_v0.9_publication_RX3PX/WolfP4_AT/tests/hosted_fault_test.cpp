#define WOLF_RADIO_PROBE_MS 45000UL
#include "../WolfP4_AT/AtBridge.cpp"
#include <cassert>
#include <iostream>
// The radio worker can be left pending forever in this mock. The actual UART
// parser and its deadlines continue to run; no radio RPC is issued in parallel.
static std::string cmd(const std::string& c){WolfUART.tx.clear();WolfUART.rx+=c+"\r\n";loop();return WolfUART.tx;}
static void elapsed(uint32_t n){fakeMs+=n;loop();}
static void completeRadio(){assert(radio);radioWork(radio.get());radioTick();}
int main(){
 setup();cmd("ATE0");cmd("AT+CWMODE=1");cmd("AT+CIPMUX=1");
 assert(cmd("AT+CIPSNTPTIME?")=="+CIPSNTPTIME:Thu Jan  1 00:00:00 1970\nOK\r\n");
 assert(cmd("AT+SNTPTIME?").find("ERROR")!=std::string::npos);
 cmd("AT+CWJAP_CUR=\"home\",\"secret\"");elapsed(301);
 WiFi.state=3;loop();assert(!online); // stale status alone cannot report a successful join
 gotIpSeq.fetch_add(1);loop();assert(online&&savedCredentials);
 assert(cmd("AT+CIPSNTPCFG=1,0,\"pool.ntp.org\",\"0.nettime.pool.ntp.org\"")=="\r\nOK\r\n");
 assert(fakeNtpCallback&&ntpRunning);timeval tv{};gettimeofday(&tv,nullptr);fakeNtpCallback(&tv);loop();
 assert(syncCount.load()==1&&Serial.tx.find("[SNTP] SYNC UTC")!=std::string::npos);
 auto t=cmd("AT+SNTPTIME?");assert(t.rfind("+SNTPTIME:",0)==0&&t.find("\r\nOK\r\n")!=std::string::npos);
 auto comma=t.find(',');assert(comma!=std::string::npos&&t[comma+4]==',');
 auto epoch=std::stoll(t.substr(10,comma-10));assert(std::llabs(epoch-tv.tv_sec)<=2);
 cmd("AT+CIPSNTPCFG=1,-3,\"pool.ntp.org\"");t=cmd("AT+SNTPTIME?");comma=t.find(',');assert(std::llabs(std::stoll(t.substr(10,comma-10))-(tv.tv_sec-10800))<=2);
 // No socket traffic while probe runs. A Refresh issued during the probe is queued,
 // not allowed to start another RPC. GMR always answers at the same UART baud.
 holdRadioForTest=true;elapsed(WOLF_RADIO_PROBE_MS);assert(radio&&std::string(radio->name)=="AP PROBE");
 assert(cmd("AT+CWLAP").empty()&&scanWaiting);assert(cmd("AT+GMR")==wolf::gmr());
 auto originalScanCalls=WiFi.scanCalls;WolfUART.tx.clear();elapsed(WOLF_RADIO_OP_MS+1);
 assert(radio&&radio->expired&&radioFault&&radioTimeouts==1&&!scanWaiting);
 assert(WolfUART.tx.find("ERROR")!=std::string::npos&&WiFi.scanCalls==originalScanCalls);
 assert(cmd("AT+GMR")==wolf::gmr());assert(cmd("AT+CIPSTA_CUR?").find("ip:\"0.0.0.0\"")!=std::string::npos);
 assert(cmd("AT+CWLAP")=="\r\nERROR\r\n"&&WiFi.scanCalls==originalScanCalls);
 elapsed(WOLF_LOSS_GRACE_MS+1);assert(!online&&WiFi.state==3);
 // A late AP result may free the worker but must not restore a stale IP.
 completeRadio();assert(!radio&&radioFault&&!isOnline());holdRadioForTest=false;
 cmd("AT+CWLAP");loop();assert(WolfUART.tx.find("+CWLAP:")!=std::string::npos&&WiFi.modeOffCalls==0);
 elapsed(5000);assert(recovering&&!online);WiFi.state=3;loop();assert(!online);
 gotIpSeq.fetch_add(1);loop();assert(online&&!radioFault&&!recovering&&ntpRunning);
 // Check real driver status 12303, distinct from a timeout, invalidates the IP.
 fakeApProbeResult=12303;elapsed(WOLF_RADIO_PROBE_MS);assert(radioFault&&!isOnline());
 assert(cmd("AT+CIPSTA_CUR?").find("ip:\"0.0.0.0\"")!=std::string::npos);
 // Start a finite HTTP request with no response. Only the socket closes, not Wi-Fi.
 fakeApProbeResult=0;elapsed(WOLF_LOSS_GRACE_MS+1);elapsed(5000);WiFi.state=3;gotIpSeq.fetch_add(1);loop();assert(online);
 assert(cmd("AT+CIPSTART=0,\"TCP\",\"wolf-sdr.com\",80").empty());runNetJob(job.get());jobTick();assert(links[0].active());
 std::string req="GET /trx_services/ionogram.php?jpeg=1&binary=1&ursiCode=TEST HTTP/1.0\r\nHost: wolf-sdr.com\r\n\r\n";
 assert(cmd("AT+CIPSEND=0,"+std::to_string(req.size()))=="OK\r\n> ");WolfUART.rx=req;loop();assert(job);runNetJob(job.get());jobTick();assert(links[0].finiteHttp);
 WolfUART.tx.clear();elapsed(WOLF_HTTP_FIRST_MS+1);assert(!links[0].active()&&online&&WolfUART.tx=="0,CLOSED\r\n");
 assert(Serial.tx.find("[HTTP] TIMEOUT link=0 service=IONOGRAM")!=std::string::npos);
 // DNS query can likewise expire without preventing AT+GMR.
 assert(cmd("AT+CIPDOMAIN=\"example.com\"").empty());assert(job&&job->kind==NetJob::DOMAIN);
 runNetJob(job.get());WolfUART.tx.clear();jobTick();assert(WolfUART.tx=="+CIPDOMAIN:1.2.3.4\r\n\r\nOK\r\n");
 std::cout<<"PASS: pending radio RPC, queued Refresh, independent GMR, timeout/late result, stale DHCP rejected, fresh GOT_IP, 12303, SNTP callback and UTC/offset, finite HTTP timeout, async DNS\n";
}

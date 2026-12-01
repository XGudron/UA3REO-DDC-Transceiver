#include "../WolfP4_AT/AtBridge.cpp"
#include <cassert>
#include <iostream>
// Exercise actual loop() with manually scheduled network completion. Mock clock, no radio.
std::string cmd(const std::string& c){WolfUART.tx.clear();WolfUART.rx+=c+"\r\n";loop();return WolfUART.tx;}
void finish(){assert(job);runNetJob(job.get());jobTick();}
void connect(int id){assert(cmd("AT+CIPSTART="+std::to_string(id)+",\"TCP\",\"example.com\",80").empty());finish();assert(links[id].active());}
int main(){
 setup();cmd("ATE0");cmd("AT+CWMODE=1");cmd("AT+CIPMUX=1");cmd("AT+CWJAP_CUR=\"home\",\"password\"");fakeMs+=301;loop();WiFi.state=3;gotIpSeq.fetch_add(1);loop();assert(online&&savedCredentials);
 // GMR waits behind an outstanding network response rather than destroying it.
 assert(cmd("AT+CIPSTART=0,\"SSL\",\"example.com\",443").empty());fakeMs+=2000;loop();
 assert(cmd("AT+GMR").empty());assert(job&&gmrPending&&!job->cancelled);WolfUART.tx.clear();runNetJob(job.get());loop();assert(WolfUART.tx==std::string("0,CONNECT\r\n\r\nOK\r\n")+wolf::gmr()&&!job&&!gmrPending&&links[0].active());assert(cmd("AT+CIPCLOSE=0")=="0,CLOSED\r\n\r\nOK\r\n");
 // Deadline produces exactly one failure. Refresh works while timed-out job still owns its socket.
 assert(cmd("AT+CIPSTART=0,\"TCP\",\"example.com\",80").empty());fakeMs+=WOLF_NET_REPLY_MS;WolfUART.tx.clear();loop();assert(WolfUART.tx=="connect fail\r\n\r\nERROR\r\nCLOSED\r\n");
 assert(cmd("AT+CWLAP").empty());loop();assert(WolfUART.tx.find("+CWLAP:")!=std::string::npos);assert(!scanning);// New connection may use the same id before the old worker returns.
 connect(0);WolfUART.tx.clear();assert(retired[0]);runNetJob(retired[0].get());jobTick();assert(WolfUART.tx.empty()&&links[0].active()&&!retired[0]);
 // HTTP request and binary stream with every byte value. Includes embedded CR/LF, +IPD-like text and NUL.
 std::string request="GET /trx_services/ionogram.php?jpeg=1&binary=1&part=0 HTTP/1.0\r\nHost: example.com\r\n\r\n";
 assert(cmd("AT+CIPSEND=0,"+std::to_string(request.size()))=="OK\r\n> ");WolfUART.tx.clear();WolfUART.rx=request;loop();assert(job&&job->kind==NetJob::SEND);assert(WolfUART.tx=="\r\nRecv "+std::to_string(request.size())+" bytes\r\n");finish();assert(WolfUART.tx.find("SEND OK")!=std::string::npos);
 std::string body="HTTP/1.0 200 OK\r\nContent-Type: image/jpeg\r\n\r\n";for(int i=0;i<256*1024;i++)body+=(char)(i%256);links[0].client()->received=body;links[0].client()->up=false;
 WolfUART.tx.clear();std::string rebuilt;size_t frames=0;uint32_t prev=0;
 while(links[0].active()){
   auto before=WolfUART.tx.size();fakeMs+=WOLF_IPD_GAP_MS;loop();auto packet=WolfUART.tx.substr(before);
   if(packet.empty())continue;
   if(packet=="0,CLOSED\r\n")break;
   assert(packet.rfind("\r\n+IPD,0,",0)==0);auto pos=packet.find(':');auto n=std::stoul(packet.substr(9,pos-9));assert(n<=WOLF_IPD_CHUNK&&packet.size()-pos-1==n);rebuilt+=packet.substr(pos+1);if(frames)assert(millis()-prev>=WOLF_IPD_GAP_MS);prev=millis();++frames;
 }
 assert(rebuilt==body&&frames>256);assert(Serial.tx.find("service=IONOGRAM status=200")!=std::string::npos);
 // Truncated CIPSEND exits data mode quickly; subsequent GMR unaffected.
 connect(0);assert(cmd("AT+CIPSEND=0,100")=="OK\r\n> ");WolfUART.rx="abc";loop();fakeMs+=WOLF_PAYLOAD_TIMEOUT_MS+1;WolfUART.tx.clear();loop();assert(payloadLink<0&&WolfUART.tx=="\r\nSEND FAIL\r\n0,CLOSED\r\n");assert(cmd("AT+GMR")==wolf::gmr());
 // A short write is never acknowledged SEND OK.
 connect(0);links[0].client()->writeLimit=2;assert(cmd("AT+CIPSEND=0,4")=="OK\r\n> ");WolfUART.rx="abcd";loop();WolfUART.tx.clear();finish();assert(WolfUART.tx=="\r\nSEND FAIL\r\n0,CLOSED\r\n"&&!links[0].active());
 // DHCP IP lost while AP status still says connected. No stale IP in AT reply.
 WiFi.ipLost=true;loop();fakeMs+=WOLF_LOSS_GRACE_MS+1;loop();assert(!online);assert(cmd("AT+CIPSTA_CUR?").find("ip:\"0.0.0.0\"")!=std::string::npos);
 WiFi.scanStart=WIFI_SCAN_FAILED;assert(cmd("AT+CWLAP").empty());assert(scanRetry);WiFi.scanStart=WIFI_SCAN_RUNNING;fakeMs+=WOLF_SCAN_RETRY_MS;loop();assert(WiFi.modeOffCalls==0);loop();assert(!scanning&&WolfUART.tx.find("+CWLAP:")!=std::string::npos);
 // No restart necessary: reassociate using saved RAM credentials; IP restored.
 fakeMs+=5000;loop();assert(recovering);WiFi.ipLost=false;WiFi.state=3;gotIpSeq.fetch_add(1);loop();assert(online&&recoverAllowed);
 connect(1);WiFi.stationIP=IPAddress(192,168,0,42);WolfUART.tx.clear();loop();assert(!links[1].active()&&WolfUART.tx.find("WIFI GOT IP")!=std::string::npos);assert(cmd("AT+CIPSTA_CUR?").find("192.168.0.42")!=std::string::npos);
 std::cout<<"PASS: ordered TLS/GMR without cancellation, late completion discarded, deadline/Refresh, "<<body.size()<<" binary bytes in "<<frames<<" paced frames, HTTP status, incomplete CIPSEND, short write, IP loss with stale AP status, scan without Hosted deinit, recovery and DHCP address change\n";
}

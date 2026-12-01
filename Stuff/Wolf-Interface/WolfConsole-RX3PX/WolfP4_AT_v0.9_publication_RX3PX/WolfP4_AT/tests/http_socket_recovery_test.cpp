#include "../WolfP4_AT/AtBridge.cpp"
#include <cassert>
#include <iostream>
// Exercise actual bridge loop/worker logic; the clock and network are mocks.
static std::string cmd(const std::string& c){WolfUART.tx.clear();WolfUART.rx+=c+"\r\n";loop();return WolfUART.tx;}
static void finish(){assert(job);runNetJob(job.get());jobTick();assert(!job);}
static void open(int id=0){assert(cmd("AT+CIPSTART="+std::to_string(id)+",\"TCP\",\"wolf-sdr.com\",80,10").empty());finish();assert(links[id].active());}
static void send(const std::string& req,int id=0){assert(cmd("AT+CIPSEND="+std::to_string(id)+","+std::to_string(req.size()))=="OK\r\n> ");WolfUART.tx.clear();WolfUART.rx=req;loop();assert(job);finish();assert(WolfUART.tx.find("SEND OK")!=std::string::npos);}
static void elapsed(uint32_t ms){fakeMs+=ms;WolfUART.tx.clear();loop();}
static const std::string poll="GET /trx_services/wolf_cluster.php?background&freq=14074000&timeout=5 HTTP/1.0\r\nHost: wolf-sdr.com\r\nConnection: close\r\n\r\n";
static const std::string post="POST /cluster HTTP/1.1\r\nHost: wolf-sdr.com\r\nContent-Length: 3\r\n\r\nabc";
static const std::string image="GET /trx_services/ionogram.php?binary=1 HTTP/1.0\r\nHost: wolf-sdr.com\r\n\r\n";
static const std::string start="AT+CIPSTART=0,\"TCP\",\"wolf-sdr.com\",80,10";
int main(){
 setup();cmd("ATE0");cmd("AT+CWMODE=1");cmd("AT+CIPMUX=1");cmd("AT+UART_CUR=921600,8,1,0,0");
 cmd("AT+CWJAP_CUR=\"home\",\"secret\"");fakeMs+=301;loop();WiFi.state=3;gotIpSeq.fetch_add(1);loop();assert(online&&recoverAllowed);
 fakeMs+=40*60*1000UL;loop();
 // A silent, still connected TCP peer after SEND OK. No Wolf AT+RST needed.
 for(int cycle=0;cycle<30;cycle++){
   open();send(cycle%2?post:poll);assert(links[0].finiteHttp&&!links[0].largeHttp&&links[0].client()->up);
   elapsed(WOLF_HTTP_SMALL_FIRST_MS-10);assert(links[0].active());
   elapsed(20);assert(!links[0].active()&&WolfUART.tx=="0,CLOSED\r\n");
   open();send(poll);links[0].client()->received="HTTP/1.0 200 OK\r\n\r\nabc";links[0].client()->up=false;
   elapsed(1);assert(WolfUART.tx.find("HTTP/1.0 200 OK")!=std::string::npos);elapsed(2);assert(!links[0].active()&&WolfUART.tx=="0,CLOSED\r\n");
 }
 assert(httpFirstTimeouts==30&&tcpOpens==60&&tcpCloses==60&&online&&ESP.restarts==0&&WiFi.reconnectCalls==0);
 // Duplicate starts while response is young remain protocol errors.
 open();send(poll);assert(cmd(start)=="ALREADY CONNECTED\r\n\r\n\r\nERROR\r\n"&&links[0].active());
 // Once a silent request has exceeded the retry grace, reclaim and execute the
 // explicit new CIPSTART. Do not autonomously retransmit the old request.
 fakeMs+=WOLF_HTTP_SMALL_RETRY_MS;assert(cmd(start)=="0,CLOSED\r\n"&&job&&job->kind==NetJob::CONNECT);finish();assert(links[0].active()&&httpReclaims==1);
 send(poll);fakeMs+=WOLF_HTTP_SMALL_RETRY_MS;links[0].client()->received="HTTP/1.0 200 OK\r\n\r\nlate";
 auto response=cmd(start);assert(response.find("ALREADY CONNECTED")!=std::string::npos&&response.find("late")!=std::string::npos&&links[0].active()&&!job&&httpReclaims==1);
 elapsed(WOLF_HTTP_SMALL_IDLE_MS+1);assert(!links[0].active()&&httpIdleTimeouts==1);
 // Known maps and unrecognized binary=1 requests retain long budgets.
 for(auto req:{image,std::string("GET /other?binary=1 HTTP/1.1\r\nHost: wolf-sdr.com\r\n\r\n"),std::string("GET /trx_services/tropo.php?jpeg=1&binary=1 HTTP/1.0\r\nHost: wolf-sdr.com\r\n\r\n")}){
   open();send(req);assert(links[0].largeHttp);elapsed(WOLF_HTTP_SMALL_FIRST_MS+10);assert(links[0].active());
   assert(cmd(start).find("ALREADY CONNECTED")!=std::string::npos&&links[0].active());
   links[0].client()->received="HTTP/1.0 200 OK\r\n\r\nimage";elapsed(1);assert(links[0].active());
   elapsed(WOLF_HTTP_SMALL_IDLE_MS+10);assert(links[0].active());
   links[0].client()->received="more";elapsed(1);assert(WolfUART.tx.find("more")!=std::string::npos);
   links[0].client()->up=false;elapsed(2);assert(!links[0].active());
 }
 // An actual no-response image expires only at its long timeout.
 open();send(image);elapsed(WOLF_HTTP_FIRST_MS+1);assert(!links[0].active()&&httpFirstTimeouts==31);
 // Telnet or arbitrary non-HTTP payload is not subject to HTTP timeouts.
 open(1);send("RX3PX\r\n",1);assert(!links[1].finiteHttp);elapsed(60000);assert(links[1].active());
 open();send(poll);elapsed(WOLF_HTTP_SMALL_FIRST_MS+10);assert(!links[0].active()&&links[1].active());
 assert(cmd("AT+CIPCLOSE=1")=="1,CLOSED\r\n\r\nOK\r\n");
 // Unsigned millisecond wrap-around does not strand a silent HTTP channel.
 fakeMs=0xfffffff0u;open();send(poll);elapsed(WOLF_HTTP_SMALL_FIRST_MS+1);assert(!links[0].active());
 assert(online&&mux&&ESP.restarts==0&&WiFi.reconnectCalls==0&&!job);
 assert(Serial.tx.find("[HTTP] RECLAIM")!=std::string::npos);
 assert(Serial.tx.find("reason=http_first_timeout")!=std::string::npos);
 assert(Serial.tx.find("reason=http_idle_timeout")!=std::string::npos);
 assert(Serial.tx.find("[HTTP] first byte")!=std::string::npos);
 assert(Serial.tx.find("heap_after=")!=std::string::npos);
 assert(Serial.tx.find("secret")==std::string::npos);
 std::cout<<"PASS: 30 silent HTTP poll failures and recoveries without AT+RST; duplicate CIPSTART reclaim, fresh/buffered response protected, idle deadline, longer map budget, Telnet unaffected, independent links, millis wraparound, diagnostic reasons\n";
}

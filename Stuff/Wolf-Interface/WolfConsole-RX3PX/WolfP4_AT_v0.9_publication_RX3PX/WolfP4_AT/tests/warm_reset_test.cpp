#include "../WolfP4_AT/AtBridge.cpp"
#include <cassert>
#include <iostream>
static std::string cmd(const std::string& c){
  WolfUART.tx.clear();WolfUART.rx+=c+"\r\n";loop();
  if(job&& !job->done.load()){runNetJob(job.get());loop();}
  return WolfUART.tx;
}
int main(){
 setup();cmd("ATE0");cmd("AT+CWMODE=1");
 assert(!mux);cmd("AT+CIPMUX=1");cmd("AT+UART_CUR=921600,8,1,0,0");
 cmd("AT+CWJAP_CUR=\"home\",\"secret\"");fakeMs+=301;loop();WiFi.state=3;gotIpSeq.fetch_add(1);loop();assert(online&&recoverAllowed);
 cmd("AT+CIPSNTPCFG=1,0,\"pool.ntp.org\"");
 cmd("AT+CIPDNS_CUR=1,\"8.8.8.8\",\"77.88.8.8\"");
 cmd("AT+CIPSERVERMAXCONN=3");
 fakeMs+=40*60*1000UL;loop();
 for(int cycle=0;cycle<30;cycle++){
   assert(cmd("AT+RST")=="\r\nOK\r\n\r\nready\r\n");
   cmd("AT+UART_CUR=921600,8,1,0,0");cmd("ATE0");
   assert(cmd("AT+GMR")==wolf::gmr());cmd("AT");cmd("AT+CIPSTATUS");cmd("AT+CIPSTA_CUR?");
   // The recorded Wolf warm handshake does not send CIPMUX=1 again.
   auto response=cmd("AT+CIPSTART=0,\"TCP\",\"wolf-sdr.com\",80,10");
   if(response!="0,CONNECT\r\n\r\nOK\r\n"){std::cerr<<"warm reset regression cycle="<<cycle<<" mux="<<mux<<" response="<<response<<"\n";return 1;}
   assert(mux&&online&&recoverAllowed&&sntpEnabled&&dnsManual&&serverMax==3);
   assert(cmd("AT+CIPSEND=0,3")=="OK\r\n> ");
   WolfUART.tx.clear();WolfUART.rx+="abc";loop();assert(job);runNetJob(job.get());loop();assert(WolfUART.tx=="\r\nRecv 3 bytes\r\n\r\nSEND OK\r\n");
   fakeMs+=2;links[0].client()->received="abc";WolfUART.tx.clear();loop();assert(WolfUART.tx=="\r\n+IPD,0,3:abc");
   assert(cmd("AT+CIPCLOSE=0")=="0,CLOSED\r\n\r\nOK\r\n");
   assert(cmd("AT+CIPCLOSE=0")=="UNLINK\r\n\r\nERROR\r\n");
   fakeMs+=15000;loop();
 }
 assert(ESP.restarts==0&&WiFi.reconnectCalls==0);
 // Explicit mode changes still work: do not force MUX=1 in every session.
 cmd("AT+CIPMUX=0");cmd("AT+RST");cmd("ATE0");assert(!mux);
 assert(cmd("AT+CIPSTART=\"TCP\",\"example.com\",80")=="CONNECT\r\n\r\nOK\r\n");
 assert(cmd("AT+CIPCLOSE")=="CLOSED\r\n\r\nOK\r\n");
 // A failed command must log the cause, not expose credentials or payloads.
 assert(cmd("AT+CIPSTART=0,\"TCP\",\"example.com\",80").find("ERROR")!=std::string::npos);
 assert(Serial.tx.find("secret")==std::string::npos);
 std::cout<<"PASS: 30 warm reset cycles after simulated 40-minute uptime; MUX/SNTP/DNS/recovery preserved; TCP send/IPD/close and explicit single-link mode\n";
}

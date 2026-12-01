#include "../WolfP4_AT/AtBridge.cpp"
#include <cassert>
#include <iostream>
static std::string cmd(const std::string& c){WolfUART.tx.clear();WolfUART.rx+=c+"\r\n";loop();return WolfUART.tx;}
int main(){
 setup();cmd("ATE0");cmd("AT+CWMODE=1");cmd("AT+CIPMUX=1");cmd("AT+UART_CUR=921600,8,1,0,0");
 cmd("AT+CWJAP_CUR=\"home\",\"secret\"");fakeMs+=301;loop();WiFi.state=3;gotIpSeq.fetch_add(1);loop();assert(online);
 assert(cmd("AT+CWJAP_CUR=\"home\",\"secret\"")=="WIFI CONNECTED\r\nWIFI GOT IP\r\n\r\nOK\r\n");assert(!joining&&online&&!radio);
 assert(cmd("AT+CIPSTART=0,\"TCP\",\"example.com\",80").empty());assert(job);
 assert(cmd("AT+GMR").empty()&&gmrPending);assert(cmd("AT+RST")=="\r\nOK\r\n\r\nready\r\n");
 assert(!gmrPending&&ESP.restarts==0&&baud==115200&&online&&!job&&retired[0]);
 WolfUART.tx.clear();runNetJob(retired[0].get());loop();assert(WolfUART.tx.empty()&&!retired[0]&&!links[0].active());
 cmd("ATE0");assert(cmd("AT+GMR")==wolf::gmr());
 // A reset during a scan must suppress the obsolete scan result, then clean it before a new scan.
 holdRadioForTest=true;cmd("AT+CWLAP");assert(radio&&scanning);
 assert(cmd("AT+RST")=="\r\nOK\r\n\r\nready\r\n");assert(!scanning&&staleScan&&radio->expired);
 WolfUART.tx.clear();radioWork(radio.get());loop();assert(WolfUART.tx.empty()&&!radio);
 holdRadioForTest=false;cmd("ATE0");auto stopped=WiFi.scanStops;cmd("AT+CWLAP");loop();assert(WiFi.scanStops>stopped&&!staleScan&&WolfUART.tx.find("+CWLAP:")!=std::string::npos);
 assert(Serial.tx.find("[RESET] logical ready")!=std::string::npos&&Serial.tx.find("secret")==std::string::npos);
 std::cout<<"PASS: same-SSID join, logical reset with pending TCP/GMR, late response suppression, stale scan cleanup, no password in diagnostic trace\n";
}

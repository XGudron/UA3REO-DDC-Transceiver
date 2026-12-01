#include "../WolfP4_AT/AtBridge.cpp"
#include <cassert>
#include <iostream>
static std::string cmd(const std::string& c){WolfUART.tx.clear();WolfUART.rx+=c+"\r\n";loop();return WolfUART.tx;}
int main(){
 setup();cmd("ATE0");cmd("AT+CWMODE=1");
 cmd("AT+UART_CUR=921600,8,1,0,0");assert(baud==921600&&prefs.getUInt("session_baud",0)==921600&&prefs.getUInt("baud",115200)==115200);
 cmd("AT+CWJAP_CUR=\"home\",\"secret\"");fakeMs+=301;loop();WiFi.state=3;gotIpSeq.fetch_add(1);loop();assert(online);
 holdRadioForTest=true;fakeMs+=600000;loop();assert(!radio&&WOLF_RADIO_PROBE_MS==0);
 ipInvalidated.store(true);assert(!isOnline());assert(cmd("AT+CIPSTA_CUR?").find("ip:\"0.0.0.0\"")!=std::string::npos);
 ipInvalidated.store(false);assert(isOnline());assert(cmd("AT+GMR")==wolf::gmr());
 assert(cmd("AT+RST")=="\r\nOK\r\n\r\nready\r\n");assert(prefs.getUInt("explicit_rst",0)==0&&ESP.restarts==0&&baud==115200&&online);
 std::cout<<"PASS: no periodic AP RPC, session UART baud saved, stale IP invalidated, unchanged GMR, logical AT reset without physical restart\n";
}

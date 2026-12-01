// WolfP4_AT v0.9 - development and hardware testing: RX3PX Gennady.
#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <Preferences.h>
#include <esp_netif.h>
#include <esp_sntp.h>
#include <sys/time.h>
#include <time.h>
#include "Config.h"
#include "Protocol.h"
#include <memory>
#include <algorithm>
#include <atomic>
#include <functional>
#include <mutex>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#ifndef WOLF_HOST_TEST
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <esp_system.h>
#include <esp_log.h>
#include <esp_heap_caps.h>
#include <esp_arduino_version.h>
#if __has_include("esp32-hal-hosted.h") && (defined(CONFIG_ESP_WIFI_REMOTE_ENABLED) || defined(CONFIG_ESP_HOSTED_ENABLED))
#include "esp32-hal-hosted.h"
#define WOLF_HOSTED_INFO 1
#endif
#endif
#include <esp_wifi.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <netinet/tcp.h>

#if !CONFIG_IDF_TARGET_ESP32P4
#error Select an ESP32-P4 board
#endif
HardwareSerial WolfUART(1);
using std::string;
using wolf::Command;
static wolf::Framer frame;
static Preferences prefs;
// Use the very same ESP-IDF console as rpc_core, not USB CDC alone.
// Never log command parameters or arbitrary UART/network payloads.
static void diagPrintf(const char* fmt,...){
#if WOLF_USB_DEBUG
  char buf[640];va_list ap;va_start(ap,fmt);vsnprintf(buf,sizeof(buf),fmt,ap);va_end(ap);
#ifdef WOLF_HOST_TEST
  Serial.printf("%s",buf);
#else
  esp_log_write(ESP_LOG_ERROR,"wolf_at","WOLF %s",buf);
#endif
#else
  (void)fmt;
#endif
}
static bool gmrPending=false;
static bool staleScan=false;
// Counters owned by the UART loop, never reset by a virtual AT+RST.
static unsigned tcpOpens=0,tcpCloses=0,httpFirstTimeouts=0,httpIdleTimeouts=0,httpReclaims=0;
struct Link {
  std::unique_ptr<WiFiClient> tcp;
  std::unique_ptr<WiFiClientSecure> ssl;
  uint64_t rxBytes=0; string httpHead; bool httpHeadDone=false;
  bool finiteHttp=false,largeHttp=false; uint32_t httpAt=0,httpStartedAt=0,openedAt=0;
  uint32_t firstLimit() const {return largeHttp?WOLF_HTTP_FIRST_MS:WOLF_HTTP_SMALL_FIRST_MS;}
  uint32_t retryLimit() const {return largeHttp?WOLF_HTTP_FIRST_MS:WOLF_HTTP_SMALL_RETRY_MS;}
  uint32_t idleLimit() const {return largeHttp?WOLF_HTTP_IDLE_MS:WOLF_HTTP_SMALL_IDLE_MS;}
  // Recognize an actual HTTP request line, not arbitrary Telnet/binary payloads.
  // Wolf binary contains GET/POST HTTP/1.x templates; recognize complete
  // request lines within a CIPSEND, without parsing or rewriting payloads.
  static bool httpRequest(const string& r){
    size_t end=r.find("\r\n");if(end==string::npos||end>2048)return false;
    static const char* methods[]={"GET ","POST ","HEAD ","PUT ","DELETE ","OPTIONS ","PATCH "};
    bool method=false;for(auto m:methods)if(r.compare(0,strlen(m),m)==0){method=true;break;}
    if(!method||end<9)return false;
    return r.compare(end-9,9," HTTP/1.0")==0||r.compare(end-9,9," HTTP/1.1")==0;
  }
  const char* service="other";
  void noteRequest(const std::vector<uint8_t>& data,int id){
    string r(data.begin(),data.end());
    if(!httpRequest(r))return;
    const char* name=nullptr;
    if(r.find("/trx_services/ionogram.php")!=string::npos)name="IONOGRAM";
    else if(r.find("/trx_services/voacap.php")!=string::npos)name="VOACAP";
    else if(r.find("/trx_services/fof2.php")!=string::npos)name="FOF2";
    else if(r.find("/trx_services/daynight.php")!=string::npos)name="DAYNIGHT";
    else if(r.find("/trx_services/propagination.php")!=string::npos)name="PROPAGATION";
    else if(r.find("/trx_services/tropo.php")!=string::npos)name="TROPO";
    // Do not classify by request byte count. Known maps and explicit
    // binary=1/jpeg=1 requests retain the long response budget.
    largeHttp=name||r.find("binary=1")!=string::npos||r.find("jpeg=1")!=string::npos;
    if(!name){
      if(r.find("/trx_services/wolf_cluster.php")!=string::npos)name="WOLF_CLUSTER";
      else if(r.find("/trx_services/cluster_rbn.php")!=string::npos)name="RBN";
      else if(r.find("/trx_services/cluster_dxsummit.php")!=string::npos)name="DXSUMMIT";
      else if(r.find("/trx_services/cluster_short-wave.php")!=string::npos)name="SHORT_WAVE";
    }
    service=name?name:"other";finiteHttp=true;httpAt=httpStartedAt=millis();httpHead.clear();httpHeadDone=false;rxBytes=0;
    diagPrintf("[HTTP] link=%d service=%s first_limit_ms=%lu\n",id,service,(unsigned long)firstLimit());
  }
  void observe(const uint8_t* b,size_t n,int id){
    if(finiteHttp){
      if(!rxBytes)diagPrintf("[HTTP] first byte link=%d service=%s wait_ms=%lu\n",id,service,(unsigned long)(millis()-httpStartedAt));
      httpAt=millis();
    }
    rxBytes+=n;
#if WOLF_USB_DEBUG
    if(!httpHeadDone){
      httpHead.append(reinterpret_cast<const char*>(b),std::min(n,(size_t)256-httpHead.size()));
      auto e=httpHead.find("\r\n");
      if(e!=string::npos||httpHead.size()>=256){
        if(httpHead.compare(0,5,"HTTP/")==0 && e!=string::npos){
          auto sp=httpHead.find(' ');if(sp!=string::npos&&sp+3<e)diagPrintf("[HTTP] link=%d service=%s status=%.3s\n",id,service,httpHead.c_str()+sp+1);
        }
        httpHead.clear();httpHeadDone=true;
      }
    }
#endif
  }
  Client* client(){return tcp?static_cast<Client*>(tcp.get()):static_cast<Client*>(ssl.get());}
  bool active(){return client()!=nullptr;}
  // Call only AFTER available()==0: do not close while Arduino's RX buffer still
  // contains unread bytes. A zero-byte MSG_PEEK on TCP means the peer sent FIN.
  bool peerClosed(){
#ifndef WOLF_HOST_TEST
    if(tcp){int fd=tcp->fd();if(fd<0)return true;uint8_t b;int n=recv(fd,&b,1,MSG_PEEK|MSG_DONTWAIT);if(n==0)return true;if(n>0)return false;}
#endif
    return !client()->connected();
  }
  void clear(){if(client())client()->stop(); tcp.reset();ssl.reset();rxBytes=0;httpHead.clear();httpHeadDone=false;service="other";finiteHttp=largeHttp=false;httpAt=httpStartedAt=openedAt=0;}
  String ip(){return tcp?tcp->remoteIP().toString():ssl->remoteIP().toString();}
  uint16_t port(){return tcp?tcp->remotePort():ssl->remotePort();}
  uint16_t local(){return tcp?tcp->localPort():ssl->localPort();}
};
static Link links[5];
// One outstanding blocking operation, with exclusive ownership of its socket.
// Only the UART loop may publish an AT response or install a completed socket.
struct NetJob {
  enum Kind { CONNECT, SEND, DOMAIN } kind=CONNECT;
  int id=0; bool tls=false; uint16_t port=0; long keep=0;
  string host; std::vector<uint8_t> data; IPAddress resolved;
  Link link; std::atomic<bool> done{false};
  bool success=false, dnsFailed=false, cancelled=false, dnsRetried=false; size_t written=0;
  uint32_t started=0;
};
static std::unique_ptr<NetJob> job;
// Quarantine timed-out jobs without forcibly deleting a task inside lwIP/TLS.
// A late job cannot publish UART output or overwrite a new socket at the same id.
static std::unique_ptr<NetJob> retired[2];
static void cancelJob();
static void jobTick();
static bool jobBusy();
// One radio control operation at a time. Only loop() owns protocol state/UART.
// A timed-out driver call is NOT killed and no second RPC is launched over it.
struct RadioJob {
  const char* name;
  std::function<int()> work;
  std::function<void(int,bool)> complete;
  std::atomic<bool> done{false};
  int result=0; uint32_t started=0, deadline=0; bool expired=false;
};
static std::unique_ptr<RadioJob> radio;
static bool radioFault=false;
static bool scanWaiting=false;
static unsigned radioTimeouts=0;
static bool radioBusy(){return bool(radio);}
static void radioWork(RadioJob* r){r->result=r->work();r->done.store(true,std::memory_order_release);}
#ifndef WOLF_HOST_TEST
static void radioTask(void* arg){radioWork(static_cast<RadioJob*>(arg));vTaskDelete(nullptr);}
#endif
static void radioTick(){
  if(!radio)return;
  if(radio->done.load(std::memory_order_acquire)){
    auto old=std::move(radio);
    if(!old->expired)old->complete(old->result,false);
#if WOLF_USB_DEBUG
    else diagPrintf("[RADIO] late completion %s result=%d\n",old->name,old->result);
#endif
    return;
  }
  if(!radio->expired&&millis()-radio->started>=radio->deadline){
    radio->expired=true;radioFault=true;++radioTimeouts;
#if WOLF_USB_DEBUG
    diagPrintf("[RADIO] TIMEOUT %s; UART stays active; no concurrent retry\n",radio->name);
#endif
    radio->complete(-1,true);
  }
}
#ifdef WOLF_HOST_TEST
static bool holdRadioForTest=false;
#endif
static bool submitRadio(const char* name,uint32_t deadline,std::function<int()> work,std::function<void(int,bool)> complete){
  if(radio)return false;
  radio.reset(new RadioJob);radio->name=name;radio->work=std::move(work);radio->complete=std::move(complete);radio->started=millis();radio->deadline=deadline;
#if WOLF_USB_DEBUG
  diagPrintf("[RADIO] start %s\n",name);
#endif
#ifdef WOLF_HOST_TEST
  if(!holdRadioForTest){radioWork(radio.get());radioTick();}
  return true;
#else
  if(xTaskCreate(radioTask,"wolf-radio",WOLF_RADIO_TASK_STACK,radio.get(),2,nullptr)==pdPASS)return true;
  radio.reset();return false;
#endif
}
static std::mutex apMutex;
struct APInfo {char ssid[33]={};uint8_t bssid[6]={};int channel=0,rssi=-127;};
static APInfo cachedAP;
static String cachedMac;
static std::atomic<uint32_t> syncCount{0}, syncAt{0}, gotIpSeq{0};
static std::atomic<bool> ipInvalidated{false};
static String initMac;
static uint32_t ipSeqBefore=0;
static bool awaitFreshIP=false;
static void requireFreshIP(){ipSeqBefore=gotIpSeq.load();awaitFreshIP=true;}
static uint32_t ntpStartedAt=0,ntpReported=0,ntpStartCount=0;
static bool ntpRunning=false;
static uint32_t lastProbeAt=0;
static void handle(const Command& c);
static uint32_t nextIpdAt=0;
static bool ipdPaced=false;
static unsigned ipdBlocks=0; static uint64_t ipdBytes=0;
static unsigned scanBadStreak=0, recoveryFailures=0;
static String savedSsid,savedPassword;
static bool savedCredentials=false;
static uint32_t lineAt=0;
static std::atomic<unsigned> uartErrors{0};
static std::atomic<int> uartLastError{0};

static bool echoOn=true,mux=false,everConnected=false,online=false,joining=false,scanning=false,autoConnect=false;
static bool wifiReady=false, dnsManual=false, sntpEnabled=false, ipdInfo=false;
static bool joinPending=false, joinStarted=false, eventsRegistered=false;
// CWAUTOCONN controls boot policy; recovery after a successful explicit join is separate.
static bool recoverAllowed=false, recovering=false;
static uint32_t recoveryAt=0, recoveryDelay=5000, offlineAt=0, healthAt=0;
static bool lossPending=false;
static unsigned scanAttempts=0, scanRequests=0, scanFailures=0, scanSuccesses=0, reconnects=0;
static bool scanRetry=false;
static uint32_t scanRetryAt=0;
static uint32_t disconnectAt=0;
static String joinSsid,joinPassword;
static uint8_t joinBssid[6]; static bool joinHasBssid=false;
static std::atomic<int> disconnectReason{0};
static IPAddress dhcpDns1,dhcpDns2,lastIP;
static bool dhcpDnsKnown=false;
static void diagNetwork(const char* stage){
#if WOLF_USB_DEBUG
  diagPrintf("[WIFI] %s status=%d ip=%s gw=%s dns1=%s dns2=%s reason=%d radioFault=%d\n",stage,(int)WiFi.status(),WiFi.localIP().toString().c_str(),WiFi.gatewayIP().toString().c_str(),WiFi.dnsIP(0).toString().c_str(),WiFi.dnsIP(1).toString().c_str(),disconnectReason.load(),radioFault);
#endif
}
static void diagCommand(const Command& c){
#if WOLF_USB_DEBUG
  diagPrintf("[AT] %s%c\n",c.name.c_str(),c.op?c.op:' ');
#endif
}
static uint32_t baud=WOLF_BOOT_BAUD,joinAt=0,payloadAt=0,scanAt=0;
static int payloadLink=-1, tzHours=0,serverMax=5,scanMask=0x7ff;
static int scanRssi=-100; static uint32_t scanAuth=0xffff; static bool scanSort=false;
static String hostName="TRX-Wolf",ntp[3]={"pool.ntp.org","0.nettime.pool.ntp.org",""};
static IPAddress dns1,dns2;
static void out(const char* s){WolfUART.print(s);}
static void out(const string& s){WolfUART.write((const uint8_t*)s.data(),s.size());}
static void ok(){out("\r\nOK\r\n");}
static void err(){out("\r\nERROR\r\n");}
static void closeLink(int id,bool report=true,const char* reason="local"){
  auto& l=links[id];if(!l.active())return;
  ++tcpCloses;
  diagPrintf("[NET] close link=%d service=%s rx=%llu reason=%s age_ms=%lu wait_ms=%lu heap_before=%lu\n",id,l.service,(unsigned long long)l.rxBytes,reason,(unsigned long)(millis()-l.openedAt),(unsigned long)(l.finiteHttp?millis()-l.httpAt:0),(unsigned long)ESP.getFreeHeap());
  l.clear();
  diagPrintf("[NET] freed link=%d heap_after=%lu\n",id,(unsigned long)ESP.getFreeHeap());
  if(report){if(mux)WolfUART.printf("%d,CLOSED\r\n",id);else out("CLOSED\r\n");}
}
static void closeAll(bool report=true){cancelJob();for(int i=0;i<5;i++)closeLink(i,report,"close_all");}
static bool isOnline(){return wifiReady && !radioFault && !ipInvalidated.load() && (!awaitFreshIP||gotIpSeq.load()!=ipSeqBefore) && WiFi.status()==WL_CONNECTED && WiFi.localIP()!=IPAddress(0,0,0,0);}
static void registerEvents(){
  if(eventsRegistered)return;
  WiFi.onEvent([](arduino_event_id_t event,arduino_event_info_t info){
    if(event==ARDUINO_EVENT_WIFI_STA_DISCONNECTED){disconnectReason.store(info.wifi_sta_disconnected.reason);ipInvalidated.store(true);}
#ifndef WOLF_HOST_TEST
    if(event==ARDUINO_EVENT_WIFI_STA_LOST_IP)ipInvalidated.store(true);
#endif
    if(event==ARDUINO_EVENT_WIFI_STA_GOT_IP){gotIpSeq.fetch_add(1);ipInvalidated.store(false);}
#ifndef WOLF_HOST_TEST
    if(event==ARDUINO_EVENT_WIFI_STA_CONNECTED){
      std::lock_guard<std::mutex> lock(apMutex);
      auto& ap=info.wifi_sta_connected;cachedAP=APInfo{};
      memcpy(cachedAP.ssid,ap.ssid,std::min((size_t)ap.ssid_len,sizeof(cachedAP.ssid)-1));
      memcpy(cachedAP.bssid,ap.bssid,6);cachedAP.channel=ap.channel;
    }
#endif
  });eventsRegistered=true;
}
static bool hostedPinsOK=true;
static void printHostedInfo(){
#ifdef WOLF_HOSTED_INFO
  uint32_t h1=0,h2=0,h3=0,c1=0,c2=0,c3=0;
  // Arduino HAL getters are cached; do not call hostedHasUpdate() here (another RPC).
  hostedGetHostVersion(&h1,&h2,&h3);hostedGetSlaveVersion(&c1,&c2,&c3);
  diagPrintf("[HOSTED] host=%lu.%lu.%lu C6=%lu.%lu.%lu\n",(unsigned long)h1,(unsigned long)h2,(unsigned long)h3,(unsigned long)c1,(unsigned long)c2,(unsigned long)c3);
  if(!(c1||c2||c3)||h1!=c1||h2!=c2||h3!=c3)diagPrintf("[HOSTED] version unknown/mismatch; check matched firmware before changing C6\n");
#endif
}
static void requestInit(const Command& c){
  if(!hostedPinsOK){err();return;}
  if(radioBusy()){err();return;}
  registerEvents();String hostname=hostName;
  if(!submitRadio("INIT",WOLF_RADIO_INIT_MS,[hostname](){
    WiFi.persistent(false);WiFi.setHostname(hostname.c_str());
    if(!WiFi.mode(WIFI_STA))return -1;
    WiFi.setAutoReconnect(false);WiFi.setSleep(false);WiFi.setHostname(hostname.c_str());
    initMac=WiFi.macAddress();
    return 0;
  },[c](int r,bool timeout){
    if(r!=0||timeout){wifiReady=false;err();return;}
    wifiReady=true;radioFault=false;cachedMac=initMac;printHostedInfo();handle(c);
  }))err();
}
static bool dnsValid(IPAddress a){return a!=IPAddress(0,0,0,0);}
static bool setDnsPair(IPAddress primary,IPAddress backup){
  if(!dnsValid(primary))return false;
  esp_netif_t* net=esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
  if(!net)return false;
  esp_netif_dns_info_t d={};d.ip.type=ESP_IPADDR_TYPE_V4;d.ip.u_addr.ip4.addr=(uint32_t)primary;
  auto e1=esp_netif_set_dns_info(net,ESP_NETIF_DNS_MAIN,&d);
  d.ip.u_addr.ip4.addr=(uint32_t)backup;auto e2=esp_netif_set_dns_info(net,ESP_NETIF_DNS_BACKUP,&d);
#if WOLF_USB_DEBUG
  diagPrintf("[DNS] set %s %s result=%d/%d\n",primary.toString().c_str(),backup.toString().c_str(),(int)e1,(int)e2);
#endif
  return e1==ESP_OK&&e2==ESP_OK;
}
static void applyDns(){
  if(!isOnline())return;
  if(WOLF_PREFER_DHCP_DNS && dhcpDnsKnown && dnsValid(dhcpDns1)){
    setDnsPair(dhcpDns1,dhcpDns2);return;
  }
  if(dnsManual&&dnsValid(dns1))setDnsPair(dns1,dns2);
  else if(dhcpDnsKnown&&dnsValid(dhcpDns1))setDnsPair(dhcpDns1,dhcpDns2);
  else if(!dnsValid(WiFi.dnsIP(0)))setDnsPair(IPAddress(8,8,8,8),IPAddress(1,1,1,1));
}
static void ntpNotice(struct timeval*){syncAt.store(millis());syncCount.fetch_add(1);}
static void startNtp(){
  if(!sntpEnabled||!isOnline())return;
  ntpStartCount=syncCount.load();esp_sntp_set_time_sync_notification_cb(ntpNotice);
  configTime(0,0,ntp[0].c_str(),ntp[1].length()?ntp[1].c_str():nullptr,ntp[2].length()?ntp[2].c_str():nullptr);
  ntpStartedAt=millis();ntpRunning=true;
#if WOLF_USB_DEBUG
  diagPrintf("[SNTP] START %s %s %s offset=%d\n",ntp[0].c_str(),ntp[1].c_str(),ntp[2].c_str(),tzHours);
#endif
}
static void ntpTick(){
  auto n=syncCount.load();
  if(n!=ntpReported){ntpReported=n;time_t t=time(nullptr);tm dt{};gmtime_r(&t,&dt);char b[32];strftime(b,sizeof(b),"%Y-%m-%d %H:%M:%S",&dt);
#if WOLF_USB_DEBUG
    diagPrintf("[SNTP] SYNC UTC %s count=%lu\n",b,(unsigned long)n);
#endif
  }
  if(!sntpEnabled||!isOnline())return;
  if(!ntpRunning||(n==ntpStartCount&&millis()-ntpStartedAt>=WOLF_NTP_RETRY_MS))startNtp();
}
static bool argNum(const Command& c,size_t i,long& n,long lo,long hi){return i<c.args.size()&&wolf::number(c.args[i],n,lo,hi);}
static string baseName(string n){if(n.size()>4&&(n.substr(n.size()-4)=="_CUR"||n.substr(n.size()-4)=="_DEF"))n.resize(n.size()-4);return n;}
static bool parseIp(const string& s,IPAddress& ip){return ip.fromString(s.c_str());}
static void startJoin(const Command& c){
  if(c.args.size()<2||c.args.size()>3||c.args[0].empty()||c.args[0].size()>32||c.args[1].size()>64||!wifiReady||radioBusy()){err();return;}
  if(c.args.size()==2&&savedCredentials&&isOnline()&&savedSsid==c.args[0].c_str()&&savedPassword==c.args[1].c_str()){
    recoverAllowed=true;
    diagPrintf("[JOIN] existing association and valid IP; no disconnect\n");
    out("WIFI CONNECTED\r\nWIFI GOT IP\r\n");ok();return;
  }
  joinHasBssid=false;
  if(c.args.size()==3){unsigned x[6];char extra; if(sscanf(c.args[2].c_str(),"%2x:%2x:%2x:%2x:%2x:%2x%c",&x[0],&x[1],&x[2],&x[3],&x[4],&x[5],&extra)!=6){err();return;}for(int i=0;i<6;i++)joinBssid[i]=x[i];joinHasBssid=true;}
  joinSsid=c.args[0].c_str();joinPassword=c.args[1].c_str();savedCredentials=false;savedSsid="";savedPassword="";
  recoverAllowed=recovering=lossPending=false;
  closeAll();
  if(online){online=false;out("WIFI DISCONNECT (0)\r\n");}
  dhcpDnsKnown=false;everConnected=false;joining=true;joinPending=false;joinStarted=false;requireFreshIP();
  if(!submitRadio("DISCONNECT BEFORE JOIN",WOLF_RADIO_OP_MS,[](){WiFi.setAutoReconnect(false);WiFi.disconnect(false,false);return 0;},[](int,bool timeout){
    if(timeout){joining=false;joinPassword="";out("\r\n+CWJAP:4\r\nFAIL\r\n");return;}
    joinPending=true;disconnectAt=millis();joinAt=disconnectAt;
  })){joining=false;joinPassword="";err();}
}
static void finishJoinFailure(int code){
  joining=joinPending=joinStarted=false;recoverAllowed=recovering=false;joinPassword="";
  if(!radioBusy())submitRadio("JOIN CLEANUP",WOLF_RADIO_OP_MS,[](){WiFi.setAutoReconnect(false);WiFi.disconnect(false,false);return 0;},[](int,bool){});
  WolfUART.printf("\r\n+CWJAP:%d\r\nFAIL\r\n",code);diagNetwork("JOIN FAIL");
}
static void wifiTick(){
  if(!wifiReady||scanning)return;
  if(radioBusy()&&!radio->expired)return;
  if(joinPending){
    if(millis()-disconnectAt<300)return;
    if(radioBusy())return;
    if(WiFi.status()==WL_CONNECTED&&!radioFault){if(millis()-disconnectAt>5000)finishJoinFailure(4);return;}
    joinPending=false;joinStarted=false;disconnectReason.store(0);joinAt=millis();requireFreshIP();
    String ssid=joinSsid,pass=joinPassword;bool has=joinHasBssid;std::vector<uint8_t> bssid(joinBssid,joinBssid+6);
    if(!submitRadio("JOIN",WOLF_RADIO_OP_MS,[ssid,pass,has,bssid](){
      WiFi.setAutoReconnect(true);WiFi.begin(ssid.c_str(),pass.c_str(),0,has?const_cast<uint8_t*>(bssid.data()):nullptr);return 0;
    },[](int,bool timeout){if(timeout){finishJoinFailure(4);return;}radioFault=false;joinStarted=true;joinAt=millis();diagNetwork("JOIN START");}))finishJoinFailure(4);
    return;
  }
  bool now=isOnline();
  if(now){lossPending=false;awaitFreshIP=false;}
  if(now&&!online&&(!joining||joinStarted)){
    online=true;lastIP=WiFi.localIP();recovering=false;recoveryDelay=5000;dhcpDns1=WiFi.dnsIP(0);dhcpDns2=WiFi.dnsIP(1);dhcpDnsKnown=true;
    applyDns();out("WIFI CONNECTED\r\nWIFI GOT IP\r\n");
    if(joining){joining=joinStarted=false;recoverAllowed=true;savedSsid=joinSsid;savedPassword=joinPassword;savedCredentials=true;joinPassword="";WiFi.setAutoReconnect(false);ok();} recoveryFailures=0;scanBadStreak=0;
    diagNetwork("GOT IP");startNtp();
  }
  if(now&&online&&WiFi.localIP()!=lastIP){
    // DHCP can assign a different address without a lasting station disconnect.
    // Existing TCP sockets are no longer valid for the old address.
    closeAll();lastIP=WiFi.localIP();dhcpDns1=WiFi.dnsIP(0);dhcpDns2=WiFi.dnsIP(1);dhcpDnsKnown=true;
    applyDns();out("WIFI GOT IP\r\n");diagNetwork("IP CHANGED");startNtp();
  }
  if(!now&&online){
    // Brief status changes while scanning must not tear down healthy sockets.
    if(!lossPending){lossPending=true;offlineAt=millis();}
    if(millis()-offlineAt>=WOLF_LOSS_GRACE_MS){
      online=false;lastIP=IPAddress(0,0,0,0);lossPending=false;dhcpDnsKnown=false;ntpRunning=false;WolfUART.printf("WIFI DISCONNECT (%d)\r\n",disconnectReason.load());
      // Do not turn remaining CIPSEND bytes into AT commands if Wi-Fi drops mid-payload.
      closeAll();everConnected=false;recoveryAt=millis();recoveryDelay=5000;diagNetwork("DISCONNECT");
    }
  }
  if(!online&&!joining&&!radioBusy()&&recoverAllowed&&(WOLF_RECOVER_AFTER_JOIN||autoConnect)){
    if(recovering && millis()-recoveryAt>=WOLF_RECOVERY_TIMEOUT_MS){
      recovering=false;++recoveryFailures;recoveryAt=millis();recoveryDelay=std::min(recoveryDelay*2,(uint32_t)30000);
      submitRadio("RECOVERY DISCONNECT",WOLF_RADIO_OP_MS,[](){WiFi.disconnect(false,false);return 0;},[](int,bool){});
      diagNetwork("RECOVERY TIMEOUT");
    }else if(!recovering&&millis()-recoveryAt>=recoveryDelay){
      bool fresh=(recoveryFailures>=2||radioFault)&&savedCredentials;
      String ssid=savedSsid,pass=savedPassword;bool has=joinHasBssid;std::vector<uint8_t> bssid(joinBssid,joinBssid+6);
      recoveryAt=millis();++reconnects;requireFreshIP();
      if(!submitRadio(fresh?"REASSOCIATE":"RECONNECT",WOLF_RADIO_OP_MS,[fresh,ssid,pass,has,bssid](){
        if(fresh){WiFi.setAutoReconnect(false);WiFi.disconnect(false,false);WiFi.begin(ssid.c_str(),pass.c_str(),0,has?const_cast<uint8_t*>(bssid.data()):nullptr);return 1;}
        return WiFi.reconnect()?1:0;
      },[](int result,bool timeout){
        recoveryAt=millis();recovering=!timeout&&result==1;
        if(recovering)radioFault=false;
        else{++recoveryFailures;recoveryDelay=std::min(recoveryDelay*2,(uint32_t)30000);}
        diagNetwork(recovering?"RECOVERY START":"RECOVERY FAILED");
      })){++recoveryFailures;}
    }
  }
  if(joining&&joinStarted&&millis()-joinAt>WOLF_JOIN_TIMEOUT_MS){
    const int reason=disconnectReason.load();
    // ESP-IDF reason 201=no AP; 202=auth fail; 15/204=handshake timeout.
    int code=reason==201?3:(reason==202||reason==15||reason==204)?2:reason?4:1;
    finishJoinFailure(code);
  }
}
// A failed/expired scan must stop the radio scan, not merely delete Arduino results.
static void finishScan(bool success){
  scanning=scanRetry=false;
  if(success){++scanSuccesses;ok();}else{++scanFailures;err();
    // A repeat driver scan failure merits a prompt AP health check, not a
    // fake empty list or a destructive WIFI_OFF/STA cycle.
    if(online&&!radioFault&&WOLF_RADIO_PROBE_MS)lastProbeAt=millis()-WOLF_RADIO_PROBE_MS;
  }
  if(!online)recoveryAt=millis();
}
static void scanFailed(int result){
#if WOLF_USB_DEBUG
  diagPrintf("[SCAN] failed result=%d attempt=%u elapsed=%lu\n",result,scanAttempts,(unsigned long)(millis()-scanAt));
#endif
  ++scanBadStreak;
  if(!submitRadio("SCAN STOP",WOLF_RADIO_OP_MS,[](){int r=(int)esp_wifi_scan_stop();WiFi.scanDelete();return r;},[](int r,bool timeout){
#if WOLF_USB_DEBUG
    diagPrintf("[SCAN] stop=%d timeout=%d\n",r,timeout);
#endif
    if(!timeout&&scanAttempts<WOLF_SCAN_ATTEMPTS){scanRetry=true;scanRetryAt=millis();}
    else finishScan(false);
  }))finishScan(false);
}
static void emitScan(int n){
  std::vector<int> idx;for(int i=0;i<std::min(n,256);i++)idx.push_back(i);
  if(n>0)scanBadStreak=0;else ++scanBadStreak;
  if(scanSort)std::sort(idx.begin(),idx.end(),[](int a,int b){return WiFi.RSSI(a)>WiFi.RSSI(b);});
  unsigned shown=0;
  for(int i:idx){int auth=wolf::legacyAuth((int)WiFi.encryptionType(i));
    if(WiFi.RSSI(i)<=scanRssi||(auth<=8&&!(scanAuth&(1u<<auth))))continue;
    // The original ESP8266 core returns legacy ENC_TYPE values, not ESP32 auth modes.
    String fields[11]={String(auth),WiFi.SSID(i),String(WiFi.RSSI(i)),WiFi.BSSIDstr(i),String(WiFi.channel(i)),"0","0","0","0","0","0"};
    String s="+CWLAP:(";bool first=true;for(int k=0;k<11;k++)if(scanMask&(1<<k)){if(!first)s+=',';s+=fields[k];first=false;}s+=")\n";out(s.c_str());++shown;
  }
  WiFi.scanDelete();
#if WOLF_USB_DEBUG
  diagPrintf("[SCAN] done raw=%d shown=%u elapsed=%lu mask=%x auth=%lx rssi=%d\n",n,shown,(unsigned long)(millis()-scanAt),scanMask,(unsigned long)scanAuth,scanRssi);
#endif
  finishScan(true);
}
static void launchScan(){
  // Do not call WIFI_OFF here. On Arduino-P4 this can deinit ESP-Hosted;
  // reinitialization is version-dependent and can trigger another reset.
  scanRetry=false;++scanAttempts;scanAt=millis();
  const bool clean=staleScan;staleScan=false;
  if(!submitRadio("SCAN START",WOLF_RADIO_OP_MS,[clean](){
    if(clean){esp_wifi_scan_stop();WiFi.scanDelete();}
    return (int)WiFi.scanNetworks(true,false,false,WOLF_SCAN_CHANNEL_MS);
  },[](int r,bool timeout){
    if(timeout){staleScan=true;finishScan(false);return;}
    scanAt=millis();
#if WOLF_USB_DEBUG
    diagPrintf("[SCAN] start request=%u attempt=%u result=%d\n",scanRequests,scanAttempts,r);
#endif
    if(r>=0){if(r==0&&scanAttempts<WOLF_SCAN_ATTEMPTS)scanFailed(0);else emitScan(r);}
    else if(r!=WIFI_SCAN_RUNNING)scanFailed(r);
  }))finishScan(false);
}
static void startScan(){
  if(!wifiReady){err();return;}
  if(radioBusy()){
    // Refresh pressed just as the optional AP probe started. Wait for that one
    // operation to finish (bounded), not for another RPC to run concurrently.
    if(!radio->expired&&!strcmp(radio->name,"AP PROBE")&&!scanWaiting){scanWaiting=true;return;}
    err();return;
  }
  if(jobBusy())cancelJob();
  ++scanRequests;scanAttempts=0;scanning=true;scanRetry=false;
  if(recovering){recovering=false;
    if(!submitRadio("SCAN CANCEL RECONNECT",WOLF_RADIO_OP_MS,[](){WiFi.disconnect(false,false);return 0;},[](int,bool timeout){if(timeout)finishScan(false);else{scanRetry=true;scanRetryAt=millis();}}))finishScan(false);
    return;
  }
  launchScan();
}
static void scanTick(){
  if(scanWaiting){
    if(radioBusy()){if(radio->expired){scanWaiting=false;err();}return;}
    scanWaiting=false;startScan();return;
  }
  if(!scanning||radioBusy())return;
  if(scanRetry){if(millis()-scanRetryAt>=WOLF_SCAN_RETRY_MS)launchScan();return;}
  int n=WiFi.scanComplete();
  if(n==WIFI_SCAN_RUNNING){if(millis()-scanAt>=WOLF_SCAN_TIMEOUT_MS)scanFailed(n);return;}
  if(n<0||(n==0&&scanAttempts<WOLF_SCAN_ATTEMPTS)){scanFailed(n);return;}
  emitScan(n);
}
static void probeTick(){
  if(!WOLF_RADIO_PROBE_MS||!isOnline()||joining||scanning||scanWaiting||radioBusy()||jobBusy()||payloadLink>=0||WolfUART.available())return;
  for(auto& l:links)if(l.active()&&l.finiteHttp)return;
  if(millis()-lastProbeAt<WOLF_RADIO_PROBE_MS)return;
  lastProbeAt=millis();
  if(!submitRadio("AP PROBE",WOLF_RADIO_OP_MS,[](){
    wifi_ap_record_t ap{};int r=(int)esp_wifi_sta_get_ap_info(&ap);
    if(r==ESP_OK){std::lock_guard<std::mutex> lock(apMutex);cachedAP=APInfo{};memcpy(cachedAP.ssid,ap.ssid,32);memcpy(cachedAP.bssid,ap.bssid,6);cachedAP.channel=ap.primary;cachedAP.rssi=ap.rssi;}
    return r;
  },[](int r,bool timeout){
    if(timeout||r!=ESP_OK){radioFault=true;requireFreshIP();
#if WOLF_USB_DEBUG
      diagPrintf("[RADIO] AP PROBE failed code=%d timeout=%d; invalidate IP\n",r,timeout);
#endif
    }
  }))return;
}
static void tcpKeepalive(WiFiClient& c,long keep){
  if(!keep)return;
  int on=1,idle=(int)keep,interval=5,count=3;
  int r1=c.setSocketOption(SOL_SOCKET,SO_KEEPALIVE,&on,sizeof(on));
  int r2=c.setSocketOption(IPPROTO_TCP,TCP_KEEPIDLE,&idle,sizeof(idle));
  int r3=c.setSocketOption(IPPROTO_TCP,TCP_KEEPINTVL,&interval,sizeof(interval));
  int r4=c.setSocketOption(IPPROTO_TCP,TCP_KEEPCNT,&count,sizeof(count));
#if WOLF_USB_DEBUG
  diagPrintf("[TCP] keepalive idle=%d results=%d/%d/%d/%d\n",idle,r1,r2,r3,r4);
#endif
}
static void runNetJob(NetJob* j){
  if(j->kind==NetJob::DOMAIN){
    j->success=(j->resolved.fromString(j->host.c_str())||(WiFi.hostByName(j->host.c_str(),j->resolved)&&dnsValid(j->resolved)))&&dnsValid(j->resolved);j->dnsFailed=!j->success;
  }else if(j->kind==NetJob::CONNECT){
    IPAddress ip;
    // For TLS let the library resolve once using the hostname (SNI).
    if(j->tls){
      j->link.ssl.reset(new WiFiClientSecure);
      if(sizeof(WOLF_TLS_CA_PEM)>1)j->link.ssl->setCACert(WOLF_TLS_CA_PEM);
      else if(WOLF_ALLOW_INSECURE_TLS)j->link.ssl->setInsecure();
      else {j->done.store(true);return;}
      j->link.ssl->setHandshakeTimeout(WOLF_TLS_HANDSHAKE_SEC);
      j->success=j->link.ssl->connect(j->host.c_str(),j->port,WOLF_SOCKET_TIMEOUT_MS);
    }else{
      if(!(ip.fromString(j->host.c_str())||(WiFi.hostByName(j->host.c_str(),ip)&&dnsValid(ip))))j->dnsFailed=true;
      else if(dnsValid(ip)){
        j->link.tcp.reset(new WiFiClient);
        j->success=j->link.tcp->connect(ip,j->port,WOLF_SOCKET_TIMEOUT_MS);
        if(j->success){j->link.tcp->setNoDelay(true);tcpKeepalive(*j->link.tcp,j->keep);}
      }else j->dnsFailed=true;
    }
  }else if(j->link.active()){
    // A partial write is a failed AT send; never replay an HTTP request automatically.
    j->written=j->link.client()->write(j->data.data(),j->data.size());
    j->success=j->written==j->data.size();
  }
  if(!j->success)j->link.clear();
  j->done.store(true,std::memory_order_release); // last access to j by worker
}
#ifndef WOLF_HOST_TEST
static void netTask(void* arg){runNetJob(static_cast<NetJob*>(arg));vTaskDelete(nullptr);}
#endif
static bool launchJob(){
#ifdef WOLF_HOST_TEST
  return true; // mock explicitly runs worker to exercise late completion
#else
  return xTaskCreate(netTask,"wolf-net",WOLF_NET_TASK_STACK,job.get(),2,nullptr)==pdPASS;
#endif
}
static void failJob(NetJob& j){
  if(j.kind==NetJob::DOMAIN){err();}
  else if(j.kind==NetJob::CONNECT){out((j.done.load(std::memory_order_acquire)&&j.dnsFailed)?"DNS Fail\r\n":"connect fail\r\n");err();out("CLOSED\r\n");}
  else{out("\r\nSEND FAIL\r\n");if(mux)WolfUART.printf("%d,CLOSED\r\n",j.id);else out("CLOSED\r\n");}
}
static void cancelJob(){if(job&&!job->cancelled){job->cancelled=true;failJob(*job);}}
static bool jobBusy(){return job&&!job->cancelled;}
static void jobTick(){
  for(auto& old:retired)if(old&&old->done.load(std::memory_order_acquire)){
#if WOLF_USB_DEBUG
    diagPrintf("[NET] late job discarded link=%d kind=%d elapsed=%lu\n",old->id,(int)old->kind,(unsigned long)(millis()-old->started));
#endif
    old->link.clear();old.reset();
  }
  if(!job)return;
  if(!job->cancelled&&millis()-job->started>=WOLF_NET_REPLY_MS){
#if WOLF_USB_DEBUG
    diagPrintf("[NET] deadline link=%d kind=%d\n",job->id,(int)job->kind);
#endif
    cancelJob();
  }
  if(!job->done.load(std::memory_order_acquire)){
    if(job->cancelled)for(auto& old:retired)if(!old){old=std::move(job);break;}
    return;
  }
  auto& j=*job;
  if(!j.cancelled){
    if(j.success&&isOnline()&&j.kind==NetJob::DOMAIN){WolfUART.printf("+CIPDOMAIN:%s\r\n",j.resolved.toString().c_str());ok();}
    else if(j.success&&isOnline()){
      links[j.id]=std::move(j.link);
      if(j.kind==NetJob::CONNECT){++tcpOpens;links[j.id].openedAt=millis();everConnected=true;if(mux)WolfUART.printf("%d,CONNECT\r\n\r\nOK\r\n",j.id);else out("CONNECT\r\n\r\nOK\r\n");}
      else {auto& l=links[j.id];if(l.finiteHttp){l.httpAt=millis();if(!l.rxBytes)l.httpStartedAt=l.httpAt;}out("\r\nSEND OK\r\n");}
    }else{
      if(j.dnsFailed&&!j.dnsRetried&&isOnline()&&millis()-j.started+500<WOLF_NET_REPLY_MS){
        IPAddress alt1,alt2;
        if(dnsManual&&dnsValid(dns1)&&WiFi.dnsIP(0)!=dns1){alt1=dns1;alt2=dns2;}
        else if(dhcpDnsKnown&&dnsValid(dhcpDns1)&&WiFi.dnsIP(0)!=dhcpDns1){alt1=dhcpDns1;alt2=dhcpDns2;}
        if(dnsValid(alt1)&&setDnsPair(alt1,alt2)){
          j.dnsRetried=true;j.dnsFailed=false;j.success=false;j.done.store(false);
          if(launchJob())return;
          j.done.store(true);j.dnsFailed=true;
        }
      }
      if(j.dnsFailed&&j.dnsRetried&&dhcpDnsKnown&&dnsValid(dhcpDns1))setDnsPair(dhcpDns1,dhcpDns2);
      failJob(j);
    }
  }
#if WOLF_USB_DEBUG
  diagPrintf("[NET] done link=%d kind=%d success=%d cancelled=%d dnsfail=%d elapsed=%lu written=%u/%u\n",j.id,(int)j.kind,j.success,j.cancelled,j.dnsFailed,(unsigned long)(millis()-j.started),(unsigned)j.written,(unsigned)j.data.size());
#endif
  j.link.clear();job.reset();
}
static void openLink(const Command& c){
  long id=0,port=0,keep=0;size_t p=0;
  if(mux){if(!argNum(c,p++,id,0,4)){diagPrintf("[NET] CIPSTART rejected: invalid link ID mux=%d argc=%u\n",mux,(unsigned)c.args.size());err();return;}}
  if(c.args.size()<p+3||c.args.size()>p+4||!argNum(c,p+2,port,1,65535)||(c.args.size()==p+4&&!argNum(c,p+3,keep,0,7200))){diagPrintf("[NET] CIPSTART rejected: syntax/port/keepalive mux=%d argc=%u\n",mux,(unsigned)c.args.size());err();return;}
  if(job){diagPrintf("[NET] CIPSTART rejected: busy link=%ld\n",id);out("busy p...\r\n");err();return;}
  if(!isOnline()){diagPrintf("[NET] CIPSTART rejected: no valid IP\n");out("no ip\r\n");err();return;}
  if(c.args[p]!="TCP"&&c.args[p]!="SSL"){diagPrintf("[NET] CIPSTART rejected: unsupported transport\n");out("Link type ERROR\r\n\r\n");err();return;}
  auto& l=links[id];
  if(l.active()){
    int avail=l.client()->available();
    if(avail==0){
      if(l.peerClosed())closeLink(id,true,"peer_closed_before_open");
      // Wolf explicitly requests reuse. Reclaim only a stalled HTTP channel,
      // never an active Telnet session or a channel with unread response bytes.
      else if(l.finiteHttp&&!l.rxBytes&&millis()-l.httpAt>=l.retryLimit()){
        ++httpReclaims;
        diagPrintf("[HTTP] RECLAIM link=%ld service=%s wait_ms=%lu\n",id,l.service,(unsigned long)(millis()-l.httpAt));
        closeLink(id,true,"http_retry_no_response");
      }
    }
    if(l.active()){
      diagPrintf("[NET] CIPSTART rejected: already connected link=%ld http=%d rx=%llu available=%d wait_ms=%lu\n",id,l.finiteHttp,(unsigned long long)l.rxBytes,avail,(unsigned long)(l.finiteHttp?millis()-l.httpAt:0));
      out("ALREADY CONNECTED\r\n\r\n");err();return;
    }
  }
  job.reset(new NetJob);job->id=id;job->tls=c.args[p]=="SSL";job->host=c.args[p+1];job->port=port;job->keep=keep;job->started=millis();
#if WOLF_USB_DEBUG
  diagPrintf("[NET] start link=%ld %s %s:%ld\n",id,c.args[p].c_str(),job->host.c_str(),port);
#endif
  if(!launchJob()){diagPrintf("[NET] CIPSTART rejected: cannot create task\n");failJob(*job);job.reset();}
}
static void sendPayload(){
  int id=payloadLink;payloadLink=-1;
  WolfUART.printf("\r\nRecv %u bytes\r\n",(unsigned)frame.data.size());
  if(job||!links[id].active()){frame.data.clear();out("\r\nSEND FAIL\r\n");return;}
  job.reset(new NetJob);job->kind=NetJob::SEND;job->id=id;job->link=std::move(links[id]);job->data.swap(frame.data);job->link.noteRequest(job->data,id);job->started=millis();
  if(!launchJob()){failJob(*job);job->link.clear();job.reset();}
}
static void networkTick(){
  if(payloadLink>=0||joining||scanning||jobBusy()||!isOnline()||!frame.line.empty()||frame.discard||WolfUART.available())return;
  if(ipdPaced){if((int32_t)(millis()-nextIpdAt)<0)return;ipdPaced=false;}
  static unsigned cursor=0;
  uint8_t buf[WOLF_IPD_CHUNK];
  for(int k=0;k<5;k++){
    int i=(cursor+k)%5;auto& l=links[i];if(!l.active())continue;Client* c=l.client();int avail=c->available();
    if(avail>0){
      int n=c->read(buf,std::min(avail,(int)sizeof(buf)));if(n<=0)continue;
      if(!ipdInfo)out(wolf::ipd(mux,i,n));else {out("\r\n+IPD,");if(mux)WolfUART.printf("%d,",i);WolfUART.printf("%d,%s,%u:",n,l.ip().c_str(),l.port());}
      // Hardware flow control is disabled. Never mix AT responses into the binary frame.
      // Pace complete frames, and bound a stalled UART write rather than spinning forever.
      size_t off=0;uint32_t at=millis();
      while(off<(size_t)n){size_t space=WolfUART.availableForWrite();size_t w=0;
        if(space)w=WolfUART.write(buf+off,std::min({(size_t)n-off,space,(size_t)128}));
        if(w){off+=w;at=millis();}else{if(millis()-at>=WOLF_UART_STALL_MS)break;delay(1);}
      }
      if(off!=(size_t)n){
        // Header already committed: no valid AT resync exists until peer resets.
        // Do not fabricate missing data or silently claim delivery.
#if WOLF_USB_DEBUG
        diagPrintf("[UART] IPD truncated link=%d bytes=%u/%d\n",i,(unsigned)off,n);
#endif
        closeLink(i,false,"uart_truncated");return;
      }
      WolfUART.flush(true); // wait for final byte to leave UART, not just enter TX queue
      l.observe(buf,n,i);++ipdBlocks;ipdBytes+=n;nextIpdAt=millis()+WOLF_IPD_GAP_MS;ipdPaced=true;cursor=(i+1)%5;return;
    }else if(l.peerClosed())closeLink(i,true,"peer_closed");
    else if(avail==0&&l.finiteHttp&&millis()-l.httpAt>=(l.rxBytes?l.idleLimit():l.firstLimit())){
      bool first=!l.rxBytes;
      if(first)++httpFirstTimeouts;else ++httpIdleTimeouts;
      diagPrintf("[HTTP] TIMEOUT link=%d service=%s rx=%llu phase=%s wait_ms=%lu\n",i,l.service,(unsigned long long)l.rxBytes,first?"first":"idle",(unsigned long)(millis()-l.httpAt));
      closeLink(i,true,first?"http_first_timeout":"http_idle_timeout");
    }
  }
}
static void replyGmr(){
  out(wolf::gmr());
  diagPrintf("[GMR] replied at %lu baud\n",(unsigned long)baud);
}
static void resetModule(bool factory){
  diagPrintf("[RESET] Wolf requested AT+%s; mode=%s baud=%lu\n",factory?"RESTORE":"RST",(!factory&&WOLF_LOGICAL_AT_RESET)?"logical":"physical",(unsigned long)baud);
  if(job)job->cancelled=true; // suppress outdated terminal response
  gmrPending=false;
  if(factory)prefs.clear();
  if(factory||!WOLF_LOGICAL_AT_RESET){
    prefs.putUInt("explicit_rst",1);ok();WolfUART.flush(true);delay(100);ESP.restart();return;
  }
  // Reset the emulated AT endpoint, not the physical P4 or ESP-Hosted stack.
  // A worker still inside a driver call is quarantined, never force-deleted.
  if(scanning||scanWaiting||(radio&&strstr(radio->name,"SCAN")))staleScan=true;
  if(radio)radio->expired=true;
  joining=joinPending=joinStarted=scanning=scanRetry=scanWaiting=false;
  recovering=lossPending=false;
  // Preserve permission to recover a previously established station connection.
  recoverAllowed=recoverAllowed&&savedCredentials;
  joinPassword="";payloadLink=-1;frame.cancel();
  closeAll(false);everConnected=false;
  // Warm reset: Wolf rechecks the AT identity but does not re-send CIPMUX.
  // Preserve negotiated session configuration (MUX, IPD, scan, DNS and SNTP).
  // Explicit configuration commands and physical/factory reset still work normally.
  echoOn=true;
  // Keep the genuine station state when healthy. Do not return an old IP after a fault.
  online=isOnline();if(!online)lastIP=IPAddress(0,0,0,0);
  ok();WolfUART.flush(true);delay(100);
  baud=prefs.getUInt("baud",WOLF_BOOT_BAUD);WolfUART.updateBaudRate(baud);
  prefs.putUInt("session_baud",baud);prefs.putUInt("explicit_rst",0);
  delay(150);out("\r\nready\r\n");
  diagPrintf("[RESET] logical ready baud=%lu online=%d mux=%d sntp=%d recovery=%d; P4 not restarted\n",(unsigned long)baud,online,mux,sntpEnabled,recoverAllowed);
}
static void handle(const Command& c){
  if(!c.valid){diagPrintf("[AT] invalid command (content omitted)\n");err();return;}diagCommand(c);const string n=baseName(c.name);long a=0,b=0;bool set=c.op=='=',query=c.op=='?';
  auto count=[&](size_t k){return set&&c.args.size()==k;};
  if(!c.op&&n=="AT"){ok();return;}
  if(!c.op&&(n=="ATE0"||n=="ATE1")){echoOn=n=="ATE1";ok();return;}
  if(!c.op&&(n=="AT+RST"||n=="AT+RESTORE")){resetModule(n=="AT+RESTORE");return;}
  if(!c.op&&n=="AT+GMR"){
    // ESP8266 handles a network command before the next command. Do not abort
    // a healthy transaction just because Wolf asks for the version.
    if(jobBusy()){gmrPending=true;diagPrintf("[GMR] deferred until pending network command finishes\n");}
    else replyGmr();
    return;
  }
  if(n=="AT+UART"){
    if(query){WolfUART.printf("+%s:%lu,8,1,0,0\r\n",c.name.c_str()+3,(unsigned long)(c.name=="AT+UART_DEF"?prefs.getUInt("baud",WOLF_BOOT_BAUD):baud));ok();return;}
    if(count(5)&&argNum(c,0,a,9600,2000000)&&c.args[1]=="8"&&c.args[2]=="1"&&c.args[3]=="0"&&c.args[4]=="0"){
      if(c.name!="AT+UART_CUR")prefs.putUInt("baud",a);ok();WolfUART.flush(true);baud=a;WolfUART.updateBaudRate(baud);
      if(prefs.getUInt("session_baud",0)!=baud)prefs.putUInt("session_baud",baud);
      delay(250);return;}
  }
  const bool needsRadio=(n=="AT+CWMODE"&&count(1)&&c.args[0]=="1")||(n=="AT+CWAUTOCONN"&&set)||(n=="AT+CWDHCP"&&set)||(n=="AT+CWLAP"&&!c.op)||(n=="AT+CWJAP"&&set);
  if(needsRadio&&!wifiReady){requestInit(c);return;}
  if(n=="AT+CWMODE") {if(query){WolfUART.printf("+%s:1\r\n",c.name.c_str()+3);ok();return;}if(count(1)&&c.args[0]=="1"&&wifiReady){ok();return;}}
  if(n=="AT+CWAUTOCONN"){if(query){WolfUART.printf("+CWAUTOCONN:%d\r\n",autoConnect);ok();return;}if(count(1)&&argNum(c,0,a,0,1)&&wifiReady){autoConnect=a;ok();return;}}
  if(n=="AT+CWDHCP") {if(query){WolfUART.printf("+%s:2\r\n",c.name.c_str()+3);ok();return;}if(count(2)&&c.args[0]=="1"&&c.args[1]=="1"&&wifiReady){ok();return;}}
  if(n=="AT+CWHOSTNAME"){if(query){WolfUART.printf("+CWHOSTNAME:%s\r\n",hostName.c_str());ok();return;}if(count(1)&&!c.args[0].empty()&&c.args[0].size()<=32){if(hostName==c.args[0].c_str()){ok();return;}hostName=c.args[0].c_str();if(!wifiReady||WiFi.setHostname(hostName.c_str())){ok();return;}}}
  if(n=="AT+CWLAPOPT"&&set&&c.args.size()>=2&&c.args.size()<=4&&argNum(c,0,a,0,1)&&argNum(c,1,b,0,2047)){long r=-100,mask=65535;if((c.args.size()<3||argNum(c,2,r,-127,0))&&(c.args.size()<4||argNum(c,3,mask,0,65535))){scanSort=a;scanMask=b;scanRssi=r;scanAuth=mask;ok();return;}}
  if(n=="AT+CWLAP"&&!c.op){startScan();return;}
  if(n=="AT+CWJAP"){if(set){startJoin(c);return;}if(query){if(!isOnline())out("No AP\r\n");else {APInfo ap;{std::lock_guard<std::mutex> lock(apMutex);ap=cachedAP;}WolfUART.printf("+%s:\"%s\",\"%02x:%02x:%02x:%02x:%02x:%02x\",%d,%d\r\n",c.name.c_str()+3,ap.ssid[0]?ap.ssid:savedSsid.c_str(),ap.bssid[0],ap.bssid[1],ap.bssid[2],ap.bssid[3],ap.bssid[4],ap.bssid[5],ap.channel,ap.rssi);}ok();return;}}
  if(n=="AT+CWQAP"&&!c.op){savedCredentials=false;savedSsid="";savedPassword="";recoverAllowed=recovering=lossPending=false;requireFreshIP();closeAll();
    if(wifiReady){if(!submitRadio("DISCONNECT",WOLF_RADIO_OP_MS,[](){WiFi.setAutoReconnect(false);WiFi.disconnect(false,false);return 0;},[](int,bool timeout){if(timeout)err();else ok();}))err();}else ok();return;}
  if(n=="AT+CIPSTA"&&query){const char* key=c.name.c_str()+3;IPAddress ip(0,0,0,0),gw(0,0,0,0),mask(0,0,0,0);if(isOnline()){ip=WiFi.localIP();gw=WiFi.gatewayIP();mask=WiFi.subnetMask();}WolfUART.printf("+%s:ip:\"%s\"\r\n+%s:gateway:\"%s\"\r\n+%s:netmask:\"%s\"\r\n",key,ip.toString().c_str(),key,gw.toString().c_str(),key,mask.toString().c_str());ok();return;}
  if(n=="AT+CIFSR"&&!c.op){WolfUART.printf("+CIFSR:STAIP,\"%s\"\r\n+CIFSR:STAMAC,\"%s\"\r\n",(isOnline()?WiFi.localIP():IPAddress(0,0,0,0)).toString().c_str(),cachedMac.c_str());ok();return;}
  if(n=="AT+CIPSTAMAC"&&query){WolfUART.printf("+%s:\"%s\"\r\n",c.name.c_str()+3,cachedMac.c_str());ok();return;}
  if(n=="AT+CIPDNS"){
    if(query){if(dnsManual){WolfUART.printf("+%s:%s\r\n",c.name.c_str()+3,dns1.toString().c_str());if(dnsValid(dns2)&&dns2!=dns1)WolfUART.printf("+%s:%s\r\n",c.name.c_str()+3,dns2.toString().c_str());}ok();return;}
    if(set&&argNum(c,0,a,0,1)){IPAddress d1(0,0,0,0),d2(0,0,0,0);if((a==0&&c.args.size()==1)||(a==1&&c.args.size()>=2&&c.args.size()<=3&&parseIp(c.args[1],d1)&&dnsValid(d1)&&(c.args.size()==2||(parseIp(c.args[2],d2)&&dnsValid(d2))))){dnsManual=a;dns1=d1;dns2=d2;applyDns();ok();return;}}
  }
  if(n=="AT+CIPMUX"){if(query){WolfUART.printf("+CIPMUX:%d\r\n",mux);ok();return;}if(count(1)&&argNum(c,0,a,0,1)){bool any=false;for(auto& l:links)any|=l.active();if(!any||mux==bool(a)){mux=a;ok();return;}}}
  if(n=="AT+CIPSERVERMAXCONN"){if(query){WolfUART.printf("+CIPSERVERMAXCONN:%d\r\n",serverMax);ok();return;}if(count(1)&&argNum(c,0,a,1,5)){serverMax=a;ok();return;}}
  if(n=="AT+CIPDINFO"){if(query){WolfUART.printf("+CIPDINFO:%d\r\n",ipdInfo);ok();return;}if(count(1)&&argNum(c,0,a,0,1)){ipdInfo=a;ok();return;}}
  if(n=="AT+CIPRECVMODE"){if(query){out("+CIPRECVMODE:0\r\n");ok();return;}if(count(1)&&c.args[0]=="0"){ok();return;}}
  if(n=="AT+CIPSTATUS"&&!c.op){bool any=false;for(auto& l:links)any|=l.active()&&l.client()->connected();WolfUART.printf("STATUS:%d\r\n",!isOnline()?5:any?3:everConnected?4:2);for(int i=0;i<5;i++)if(links[i].active()&&links[i].client()->connected()){auto& l=links[i];WolfUART.printf("+CIPSTATUS:%d,\"%s\",\"%s\",%u,%u,0\r\n",i,l.ssl?"SSL":"TCP",l.ip().c_str(),l.port(),l.local());}ok();return;}
  if(n=="AT+CIPSTART"&&set){openLink(c);return;}
  if(n=="AT+CIPCLOSE"){if((mux&&count(1)&&argNum(c,0,a,0,5))||(!mux&&!c.op)){if(a==5){closeAll();ok();}else if(jobBusy()&&job->id==a){cancelJob();ok();}else if(links[a].active()){closeLink(a,true,"at_cipclose");ok();}else{if(mux)out("UNLINK\r\n");diagPrintf("[NET] CIPCLOSE: no active link=%ld mux=%d\n",a,mux);err();}return;}diagPrintf("[NET] CIPCLOSE rejected: syntax mux=%d argc=%u\n",mux,(unsigned)c.args.size());}
  if(n=="AT+CIPSEND"&&set){if(job){out("busy p...\r\n");err();return;}size_t p=0;if(mux&&!argNum(c,p++,a,0,4)){err();return;}if(c.args.size()!=p+1||!argNum(c,p,b,1,2048) ){err();return;}if(!links[a].active()||!links[a].client()->connected()){out("link is not valid\r\n");err();return;}payloadLink=a;payloadAt=millis();frame.beginPayload(b);out("OK\r\n> ");return;}
  if(n=="AT+CIPSNTPCFG"){
    if(query){WolfUART.printf("+CIPSNTPCFG:%d",sntpEnabled);if(sntpEnabled){WolfUART.printf(",%d",tzHours);for(auto& s:ntp)if(s.length())WolfUART.printf(",\"%s\"",s.c_str());}out("\r\n");ok();return;}
    if(set&&argNum(c,0,a,0,1)){if(a==0&&c.args.size()==1){sntpEnabled=false;ntpRunning=false;esp_sntp_stop();ok();return;}if(a==1&&c.args.size()>=2&&c.args.size()<=5&&argNum(c,1,b,-12,14)){sntpEnabled=true;tzHours=b;for(int i=0;i<3;i++)ntp[i]=i+2<(int)c.args.size()?c.args[i+2].c_str():"";if(!ntp[0].length())ntp[0]="pool.ntp.org";startNtp();ok();return;}}
  }
  if((n=="AT+SNTPTIME"||n=="AT+CIPSNTPTIME")&&query){
    timeval tv{};gettimeofday(&tv,nullptr);
    bool valid=sntpEnabled&&tv.tv_sec>=WOLF_VALID_EPOCH;
    if(n=="AT+SNTPTIME"&&!valid){out("+SNTPTIME:Enable SNTP first (AT+CIPSNTPCFG)\r\n");err();return;}
    time_t t=valid?tv.tv_sec+tzHours*3600:0;tm dt{};gmtime_r(&t,&dt);char b[48];
    if(n=="AT+SNTPTIME"){strftime(b,sizeof(b),"%Y-%m-%d %H:%M:%S",&dt);WolfUART.printf("+SNTPTIME:%lld,%03u,%s\r\nOK\r\n",(long long)t,(unsigned)(tv.tv_usec/1000),b);}
    else{asctime_r(&dt,b);WolfUART.printf("+CIPSNTPTIME:%sOK\r\n",b);}
    return;
  }
  if(n=="AT+CIPDOMAIN"&&count(1)&&!job){if(!isOnline()){err();return;}job.reset(new NetJob);job->kind=NetJob::DOMAIN;job->id=-1;job->host=c.args[0];job->started=millis();if(!launchJob()){failJob(*job);job.reset();}return;}
  // ESP_ATMod 0.5.2 has no GSLP handler. Preserve its ERROR, not a fake sleep/reset.
#if WOLF_USB_DEBUG
  diagPrintf("[AT] rejected %s\n",c.name.c_str());
#endif
  err();
}
void setup(){
#if WOLF_USB_DEBUG
 #ifdef WOLF_HOST_TEST
  Serial.begin(115200);
#endif
  diagPrintf("[BOOT] WolfP4_AT 0.9 / real SDK %s\n",ESP.getSdkVersion());
#ifndef WOLF_HOST_TEST
  diagPrintf("[BOOT] reset_reason=%d Arduino core=%s\n",(int)esp_reset_reason(),ESP_ARDUINO_VERSION_STR);
#endif
#endif
#ifdef WOLF_HOSTED_INFO
  uint32_t hm=0,hn=0,hp=0;hostedGetHostVersion(&hm,&hn,&hp);
  diagPrintf("[HOSTED] host build=%lu.%lu.%lu\n",(unsigned long)hm,(unsigned long)hn,(unsigned long)hp);
  int8_t pins[7]={};hostedGetPins(&pins[0],&pins[1],&pins[2],&pins[3],&pins[4],&pins[5],&pins[6]);
  diagPrintf("[HOSTED] SDIO clk=%d cmd=%d d0=%d d1=%d d2=%d d3=%d reset=%d\n",pins[0],pins[1],pins[2],pins[3],pins[4],pins[5],pins[6]);
  for(auto pin:pins)if(pin==WOLF_UART_RX||pin==WOLF_UART_TX)hostedPinsOK=false;
  if(!hostedPinsOK)diagPrintf("[HOSTED] FATAL pin conflict with Wolf UART; no radio startup\n");
#endif
  prefs.begin("wolfat",false);
  const uint32_t defaultBaud=prefs.getUInt("baud",WOLF_BOOT_BAUD);
  const bool explicitReset=prefs.getUInt("explicit_rst",0)!=0;
  bool unexpectedSW=false;
#ifndef WOLF_HOST_TEST
  unexpectedSW=esp_reset_reason()==ESP_RST_SW&&!explicitReset;
#endif
  baud=defaultBaud;
  if(WOLF_RESUME_BAUD_ON_SW_RESET&&unexpectedSW){
    const uint32_t last=prefs.getUInt("session_baud",defaultBaud);
    if(last>=9600&&last<=2000000)baud=last;
  }
  if(explicitReset)prefs.putUInt("explicit_rst",0);
  if(prefs.getUInt("session_baud",0)!=baud)prefs.putUInt("session_baud",baud);
  diagPrintf("[BOOT] previous_AT_reset=%d unexpected_SW=%d selected_uart=%lu default=%lu\n",explicitReset,unexpectedSW,(unsigned long)baud,(unsigned long)defaultBaud);
  WolfUART.setRxBufferSize(WOLF_UART_RX_BUFFER);WolfUART.setTxBufferSize(WOLF_UART_TX_BUFFER);
  WolfUART.begin(baud,SERIAL_8N1,WOLF_UART_RX,WOLF_UART_TX);
#ifndef WOLF_HOST_TEST
  WolfUART.onReceiveError([](hardwareSerial_error_t e){uartLastError.store((int)e);uartErrors.fetch_add(1);});
#if WOLF_USB_DEBUG
  diagPrintf("[BOOT] reset_reason=%d uart=%lu\n",(int)esp_reset_reason(),(unsigned long)baud);
#endif
#endif
  out("\r\nready\r\n");
  // Wi-Fi initialized lazily by the Wolf startup commands. No debug on this UART.
}
void loop(){
  radioTick();wifiTick();scanTick();jobTick();
  if(payloadLink>=0&&!WolfUART.available()&&millis()-payloadAt>WOLF_PAYLOAD_TIMEOUT_MS){int id=payloadLink;payloadLink=-1;frame.cancel();out("\r\nSEND FAIL\r\n");closeLink(id,true,"uart_payload_timeout");}
  if(payloadLink<0&&!WolfUART.available()&&(!frame.line.empty()||frame.discard)&&millis()-lineAt>WOLF_LINE_TIMEOUT_MS){frame.cancel();}
  for(int i=0;i<4096&&WolfUART.available();i++){
    int v=WolfUART.read();if(v<0)break;lineAt=millis();if(payloadLink>=0)payloadAt=lineAt;
    if(payloadLink<0&&echoOn)WolfUART.write((uint8_t)v);
    auto event=frame.feed((uint8_t)v);
    if(event==wolf::Framer::LINE){string line=frame.line;frame.clearLine();if(line.empty())continue;auto c=wolf::parse(line);if(joining||scanning||scanWaiting){
        // Allow diagnostic identity and software reset even during a slow scan/join.
        if(c.valid&&(c.name=="AT+GMR"||c.name=="AT+RST"||c.name=="AT"))handle(c);
        else out("\r\nbusy p...\r\n");continue;}handle(c);}
    else if(event==wolf::Framer::PAYLOAD)sendPayload();
    else if(event==wolf::Framer::OVERFLOW)err();
  }
  radioTick();jobTick();
  if(gmrPending&&!jobBusy()){gmrPending=false;replyGmr();}
  networkTick();ntpTick();probeTick();
#if WOLF_USB_DEBUG
  if(millis()-healthAt>=WOLF_HEALTH_INTERVAL_MS){healthAt=millis();unsigned active=0;for(auto& l:links)if(l.active())++active;
    diagPrintf("[HEALTH] ms=%lu wifi=%d online=%d join=%d scan=%d recovery=%d sockets=%u scan_ok=%u scan_fail=%u reconnects=%u heap=%lu job=%d retired=%d ipd_blocks=%u ipd_bytes=%llu uart_errors=%u last_uart_error=%d baud=%lu\n",(unsigned long)millis(),wifiReady?(int)WiFi.status():-1,online,joining,scanning,recovering,active,scanSuccesses,scanFailures,reconnects,(unsigned long)ESP.getFreeHeap(),job?1:0,(retired[0]?1:0)+(retired[1]?1:0),ipdBlocks,(unsigned long long)ipdBytes,uartErrors.load(),uartLastError.load(),(unsigned long)baud);
    diagPrintf("[TCP_HEALTH] opened=%u closed=%u http_first_timeout=%u http_idle_timeout=%u reclaimed=%u\n",tcpOpens,tcpCloses,httpFirstTimeouts,httpIdleTimeouts,httpReclaims);
    diagPrintf("[RADIO] pending=%s fault=%d timeouts=%u ntp_sync=%lu ntp_age_ms=%lu\n",radio?radio->name:"none",radioFault,radioTimeouts,(unsigned long)syncCount.load(),(unsigned long)(syncCount.load()?millis()-syncAt.load():0));
#ifndef WOLF_HOST_TEST
    diagPrintf("[DMA] free=%lu largest=%lu\n",(unsigned long)heap_caps_get_free_size(MALLOC_CAP_INTERNAL|MALLOC_CAP_DMA),(unsigned long)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL|MALLOC_CAP_DMA));
#endif
  }
#endif
  delay(1);
}

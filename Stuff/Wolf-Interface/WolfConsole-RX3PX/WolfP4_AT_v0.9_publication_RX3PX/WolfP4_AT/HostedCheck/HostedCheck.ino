// WolfP4_AT v0.9 - development and hardware testing: RX3PX Gennady.
// Standalone P4/C6 test. No Wolf UART, no OTA writes, no automatic resets.
#include <WiFi.h>
#include <esp_system.h>
#include <esp_log.h>
#include <stdarg.h>
static void trace(const char* fmt,...){char b[512];va_list a;va_start(a,fmt);vsnprintf(b,sizeof b,fmt,a);va_end(a);esp_log_write(ESP_LOG_ERROR,"hosted_check","CHECK %s",b);}
#include <esp_heap_caps.h>
#include <esp_arduino_version.h>
#include "esp32-hal-hosted.h"
#include "LocalConfig.h"
#if !CONFIG_IDF_TARGET_ESP32P4 || !CONFIG_ESP_HOSTED_ENABLED
#error Select the same ESP32-P4 ESP-Hosted board as WolfP4_AT
#endif
static const size_t total=1024*1024;
static unsigned cycle=0,passed=0,failed=0;
static bool initialized=false;
static void info(){
  uint32_t a,b,c,x,y,z;hostedGetHostVersion(&a,&b,&c);hostedGetSlaveVersion(&x,&y,&z);
  trace("[HOSTED] host=%lu.%lu.%lu slave=%lu.%lu.%lu\n",(unsigned long)a,(unsigned long)b,(unsigned long)c,(unsigned long)x,(unsigned long)y,(unsigned long)z);
}
static void scan(){
  trace("[SCAN] begin\n");
  int n=WiFi.scanNetworks(false,false,false,120);
  trace("[SCAN] result=%d\n",n);WiFi.scanDelete();
}
static bool download(){
  IPAddress server;if(!server.fromString(TEST_SERVER)){trace("[TEST] set TEST_SERVER IPv4\n");return false;}
  WiFiClient c;uint32_t start=millis();
  if(!c.connect(server,TEST_PORT,5000)){trace("[TEST] TCP failed\n");return false;}
  c.printf("GET /pattern HTTP/1.0\r\nHost: %s\r\nConnection: close\r\n\r\n",TEST_SERVER);
  String header;bool headerDone=false;size_t got=0;uint32_t last=millis();uint8_t b[1024];
  while(millis()-last<5000 && millis()-start<60000){
    int a=c.available();if(a<=0){if(!c.connected())break;delay(1);continue;}
    int n=c.read(b,min(a,(int)sizeof(b)));if(n<=0)continue;last=millis();
    for(int i=0;i<n;i++){
      if(!headerDone){header+=(char)b[i];if(header.length()>4096){c.stop();return false;}if(header.endsWith("\r\n\r\n")){if(!header.startsWith("HTTP/1.0 200 ")&&!header.startsWith("HTTP/1.1 200 ")){trace("[TEST] HTTP error\n");c.stop();return false;}headerDone=true;}}
      else{if(got>=total||b[i]!=(uint8_t)(got%251)){trace("[TEST] mismatch offset=%lu\n",(unsigned long)got);c.stop();return false;}++got;}
    }
    if(got==total)break;
    delay(1);
  }
  c.stop();trace("[TEST] bytes=%lu elapsed=%lu ms\n",(unsigned long)got,(unsigned long)(millis()-start));return headerDone&&got==total;
}
void setup(){
  delay(1000);
  trace("\n[BOOT] HostedCheck core=%s IDF=%s reset=%d\n",ESP_ARDUINO_VERSION_STR,ESP.getSdkVersion(),(int)esp_reset_reason());
  int8_t p[7]={};hostedGetPins(p,p+1,p+2,p+3,p+4,p+5,p+6);
  trace("[HOSTED] SDIO clk=%d cmd=%d d0=%d d1=%d d2=%d d3=%d reset=%d\n",p[0],p[1],p[2],p[3],p[4],p[5],p[6]);
  trace("[INIT] WiFi.mode\n");
  WiFi.persistent(false);if(!WiFi.mode(WIFI_STA)){trace("[INIT] failed\n");return;}
  initialized=true;info();WiFi.setSleep(false);WiFi.setAutoReconnect(true);scan();
  if(!TEST_SSID[0]){trace("[MODE] scan-only; no Wi-Fi credentials needed\n");return;}
  WiFi.begin(TEST_SSID,TEST_PASSWORD);
  trace("[JOIN] waiting for DHCP\n");
  uint32_t at=millis();while(WiFi.status()!=WL_CONNECTED&&millis()-at<30000)delay(250);
  trace("[JOIN] status=%d IP=%s\n",WiFi.status(),WiFi.localIP().toString().c_str());
}
void loop(){
  if(!initialized){delay(1000);return;}
  if(!TEST_SSID[0]){++cycle;trace("[CYCLE] scan-only %u\n",cycle);scan();delay(5000);return;}
  if(!TEST_SERVER[0]){++cycle;trace("[CYCLE] associated-only %u status=%d IP=%s\n",cycle,WiFi.status(),WiFi.localIP().toString().c_str());scan();delay(5000);return;}
  ++cycle;trace("[CYCLE] %u status=%d IP=%s heap=%lu DMA=%lu\n",cycle,WiFi.status(),WiFi.localIP().toString().c_str(),(unsigned long)ESP.getFreeHeap(),(unsigned long)heap_caps_get_free_size(MALLOC_CAP_INTERNAL|MALLOC_CAP_DMA));
  if(WiFi.status()==WL_CONNECTED && WiFi.localIP()!=IPAddress(0,0,0,0)){if(download())++passed;else ++failed;}else ++failed;
  trace("[RESULT] pass=%u fail=%u\n",passed,failed);
  if(cycle%5==0)scan();
  delay(3000);
}

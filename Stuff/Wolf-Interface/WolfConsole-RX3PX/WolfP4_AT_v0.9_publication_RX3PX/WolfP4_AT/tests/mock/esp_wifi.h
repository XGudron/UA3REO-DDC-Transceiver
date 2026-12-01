#pragma once
#include "WiFi.h"
inline int esp_wifi_scan_stop(){++WiFi.scanStops;return 0;}
struct wifi_ap_record_t {uint8_t ssid[33]={};uint8_t bssid[6]={};uint8_t primary=6;int8_t rssi=-40;};
inline int fakeApProbeResult=0;
inline int esp_wifi_sta_get_ap_info(wifi_ap_record_t* ap){memcpy(ap->ssid,"Test",4);return fakeApProbeResult;}

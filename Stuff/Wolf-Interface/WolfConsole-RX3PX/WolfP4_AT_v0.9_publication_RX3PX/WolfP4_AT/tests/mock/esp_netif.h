#pragma once
#include "WiFi.h"
struct esp_netif_t{};inline esp_netif_t* esp_netif_get_handle_from_ifkey(const char*){static esp_netif_t n;return &n;}
#define ESP_IPADDR_TYPE_V4 0
#define ESP_NETIF_DNS_MAIN 0
#define ESP_NETIF_DNS_BACKUP 1
#define ESP_OK 0
struct esp_netif_dns_info_t{struct{int type;struct{struct{uint32_t addr;}ip4;}u_addr;}ip;};
inline int esp_netif_set_dns_info(esp_netif_t*,int idx,esp_netif_dns_info_t* d){uint32_t x=d->ip.u_addr.ip4.addr;IPAddress a(x&255,(x>>8)&255,(x>>16)&255,x>>24);if(idx)WiFi.d2=a;else WiFi.d1=a;return 0;}

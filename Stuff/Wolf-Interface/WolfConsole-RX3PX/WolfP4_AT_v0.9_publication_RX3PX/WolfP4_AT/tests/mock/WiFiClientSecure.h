#pragma once
#include "WiFi.h"
class WiFiClientSecure:public Client{public:void setCACert(const char*){} void setInsecure(){} void setHandshakeTimeout(int){} bool connect(const char*,uint16_t,int){return true;}};

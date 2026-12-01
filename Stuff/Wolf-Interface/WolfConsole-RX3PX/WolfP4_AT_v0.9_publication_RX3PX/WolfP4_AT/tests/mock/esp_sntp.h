#pragma once
inline void esp_sntp_stop(){} inline void configTime(int,int,const char*,const char*,const char*){}
#include <sys/time.h>
inline void (*fakeNtpCallback)(struct timeval*)=nullptr;
inline void esp_sntp_set_time_sync_notification_cb(void (*cb)(struct timeval*)){fakeNtpCallback=cb;}

#pragma once
#include <cstdint>
#include <cstddef>
#include <cstdio>
#include <cstdarg>
#include <string>
#include <vector>
#include <cstdlib>
#include <cstring>
#include <algorithm>
#define CONFIG_IDF_TARGET_ESP32P4 1
#define SERIAL_8N1 0
using std::size_t;
class String { std::string s; public: String(){} String(const char* x):s(x?x:""){} String(int x):s(std::to_string(x)){} String(const std::string& x):s(x){} const char* c_str()const{return s.c_str();} size_t length()const{return s.length();} String& operator+=(char x){s+=x;return *this;} String& operator+=(const String& x){s+=x.s;return *this;} bool operator==(const char* x)const{return s==x;} };
inline uint32_t fakeMs=0; inline uint32_t millis(){return fakeMs;} inline void delay(uint32_t n){fakeMs+=n;}
struct HardwareSerial{std::string tx,rx; HardwareSerial(int=0){} void begin(unsigned,int=0,int=0,int=0){} void setRxBufferSize(size_t){} void setTxBufferSize(size_t){} void updateBaudRate(unsigned){} void print(const char* x){tx+=x;} void printf(const char* f,...){char b[2048];va_list a;va_start(a,f);vsnprintf(b,sizeof b,f,a);va_end(a);tx+=b;} size_t write(const uint8_t* b,size_t n){tx.append((const char*)b,n);return n;} size_t write(uint8_t b){tx+=(char)b;return 1;} size_t availableForWrite(){return 128;} void flush(bool=true){} int available(){return rx.size();} int read(){if(rx.empty())return -1;int b=(uint8_t)rx[0];rx.erase(0,1);return b;}}; inline HardwareSerial Serial;
struct { const char* getSdkVersion(){return "mock";} unsigned restarts=0; void restart(){++restarts;} unsigned getFreeHeap(){return 100000;} } ESP;

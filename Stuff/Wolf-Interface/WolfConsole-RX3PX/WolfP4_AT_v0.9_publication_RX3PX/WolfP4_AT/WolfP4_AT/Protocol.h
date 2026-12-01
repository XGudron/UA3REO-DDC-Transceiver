#pragma once
#include <string>
#include <vector>
#include <cstdint>
#include <cstdlib>
#include <cerrno>
namespace wolf {
// ESP32 auth modes 0..4 -> ESP8266 ENC_TYPE_NONE/WEP/TKIP/CCMP/AUTO.
// Modern WPA3 modes have no original equivalent; advertise as secured CCMP/AUTO.
inline int legacyAuth(int mode){switch(mode){case 0:return 7;case 1:return 5;case 2:return 2;case 3:return 4;case 4:return 8;case 6:return 4;case 7:return 8;default:return 255;}}
// Compatibility identity, deliberately NOT the actual P4 SDK/core version.
inline const char* gmr(){return "AT version:1.7.0.0 (partial)\r\nSDK version:2.2.2-dev(38a443e)\r\nVersion ESP_ATMod:0.5.2\r\nArduino core version:3.1.2\r\nOK\r\n";}
inline bool number(const std::string& s, long& n, long lo, long hi) {
  if(s.empty()) return false;
  char* end=nullptr; errno=0; n=strtol(s.c_str(),&end,10);
  return !errno && end==s.c_str()+s.size() && n>=lo && n<=hi;
}
inline bool csv(const std::string& s,std::vector<std::string>& out) {
  out.clear(); std::string field; bool quote=false, ended=false, started=false;
  for(size_t i=0;i<s.size();++i){ char c=s[i];
    if(quote){ if(c=='\\' && i+1<s.size() && (s[i+1]=='"'||s[i+1]=='\\'||s[i+1]==',')) field+=s[++i];
      else if(c=='"'){quote=false;ended=true;} else field+=c; }
    else if(c==','){out.push_back(field);field.clear();ended=started=false;}
    else if(c=='"' && !started){quote=true;started=true;}
    else if(ended || c=='"') return false;
    else {field+=c;started=true;}
  }
  if(quote) return false;
  out.push_back(field); return true;
}
struct Command {std::string name; std::vector<std::string> args; char op=0; bool valid=false;};
inline Command parse(const std::string& s){
  Command c; if(s.size()<2||s.compare(0,2,"AT")) return c;
  auto p=s.find_first_of("=?"); c.name=s.substr(0,p);
  if(p!=std::string::npos){c.op=s[p]; if(c.op=='?' && p+1!=s.size()) return c;
    if(c.op=='=' && !csv(s.substr(p+1),c.args)) return c;}
  c.valid=true; return c;
}
// Payload mode counts bytes, not lines; CR/LF and zero are valid payload bytes.
struct Framer {
  enum Event {NONE,LINE,PAYLOAD,OVERFLOW};
  std::string line; std::vector<uint8_t> data; size_t remaining=0; bool discard=false;
  Event feed(uint8_t b){
    if(remaining){ data.push_back(b); return --remaining?NONE:PAYLOAD; }
    if(b=='\n'){ if(discard){discard=false;line.clear();return OVERFLOW;}
      if(!line.empty()&&line.back()=='\r')line.pop_back();
      return LINE; }
    if(discard)return NONE;
    if(line.size()>=512){line.clear();discard=true;return NONE;}
    line+=static_cast<char>(b);return NONE;
  }
  void clearLine(){line.clear();}
  void beginPayload(size_t n){data.clear();data.reserve(n);remaining=n;}
  void cancel(){remaining=0;data.clear();line.clear();discard=false;}
};
inline std::string ipd(bool mux,int id,size_t len){return "\r\n+IPD,"+(mux?std::to_string(id)+",":"")+std::to_string(len)+":";}
}

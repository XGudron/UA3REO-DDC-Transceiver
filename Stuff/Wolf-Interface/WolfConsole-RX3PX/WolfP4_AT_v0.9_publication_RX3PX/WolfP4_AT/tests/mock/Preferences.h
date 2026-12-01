#pragma once
#include <map>
#include <string>
struct Preferences{std::map<std::string,unsigned> values;void begin(const char*,bool){} unsigned getUInt(const char* k,unsigned d){auto i=values.find(k);return i==values.end()?d:i->second;} void putUInt(const char* k,unsigned v){values[k]=v;} void clear(){values.clear();}};

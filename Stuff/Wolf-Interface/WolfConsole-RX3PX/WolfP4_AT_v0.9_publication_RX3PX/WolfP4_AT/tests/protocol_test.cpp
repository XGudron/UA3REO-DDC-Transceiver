#include "../WolfP4_AT/Protocol.h"
#include <cassert>
#include <iostream>
using namespace wolf;
int main(){
 const std::string version=gmr();
 assert(version=="AT version:1.7.0.0 (partial)\r\nSDK version:2.2.2-dev(38a443e)\r\nVersion ESP_ATMod:0.5.2\r\nArduino core version:3.1.2\r\nOK\r\n");
 assert(version.find("SDK version:2.2.2")!=std::string::npos);
 assert(version.find("Version ESP_ATMod:0.5.2")!=std::string::npos);
 auto c=parse("AT+UART_CUR=921600,8,1,0,0");assert(c.valid&&c.name=="AT+UART_CUR"&&c.args.size()==5&&c.args[0]=="921600");
 c=parse("AT+CWJAP_CUR=\"My network, home\",\"p\\\"a\\\\ss\"");assert(c.valid&&c.args[0]=="My network, home"&&c.args[1]=="p\"a\\ss");
 c=parse("AT+CWJAP_CUR=\"open\",\"\"");assert(c.valid&&c.args[1].empty());
 c=parse("AT+CIPSTART=0,\"SSL\",\"example.org\",443,10");assert(c.valid&&c.args[1]=="SSL"&&c.args[4]=="10");
 assert(!parse("AT+CWJAP=\"bad").valid);assert(!parse("AT+X?foo").valid);assert(!parse("garbage").valid);
 long n;assert(number("921600",n,9600,2000000)&&n==921600);assert(!number("9999999999999999999999999",n,0,10));assert(!number("1x",n,0,10));
 Framer f;std::string line="AT+CIPSEND=1,5\r\n";for(size_t i=0;i<line.size();i++)assert(f.feed(line[i])==(i==line.size()-1?Framer::LINE:Framer::NONE));assert(f.line=="AT+CIPSEND=1,5");f.clearLine();f.beginPayload(5);
 const uint8_t bytes[]={0,13,10,255,65};for(size_t i=0;i<5;i++)assert(f.feed(bytes[i])==(i==4?Framer::PAYLOAD:Framer::NONE));assert(f.data==std::vector<uint8_t>(bytes,bytes+5));
 for(int i=0;i<600;i++){f.feed('a');}assert(f.feed('\n')==Framer::OVERFLOW);assert(f.feed('A')==Framer::NONE);assert(f.feed('\n')==Framer::LINE);assert(f.line=="A");f.cancel();
 assert(ipd(true,1,1024)=="\r\n+IPD,1,1024:");assert(ipd(false,0,2)=="\r\n+IPD,2:");
 std::cout<<"PASS: exact GMR, AT parser, escaped CSV, empty password, numeric validation, binary payload, overflow recovery, IPD headers\n";
}

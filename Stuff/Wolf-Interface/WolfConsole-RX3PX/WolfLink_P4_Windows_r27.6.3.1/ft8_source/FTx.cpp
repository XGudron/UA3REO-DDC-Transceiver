// Decode one UTC slot from the local TCI receiver, 24 kHz signed little-endian mono.
#include "FtxReceiver.h"
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#ifdef _WIN32
#include <io.h>
#include <fcntl.h>
#endif
static void output(const LocalDecode &r){
 std::printf("%s  %d Hz  %s\n",r.mode,r.df,r.message);
}
int main(int argc,char **argv){
 #ifdef _WIN32
 _setmode(_fileno(stdin),_O_BINARY);
 #endif
 if(argc!=2||(std::strcmp(argv[1],"FT4")&&std::strcmp(argv[1],"FT8")))return 2;
 bool ft4=std::strcmp(argv[1],"FT4")==0;int size=ft4?180000:360000;
 std::vector<int16_t> raw(size),pcm(ft4?75000:150000);
 if(std::fread(raw.data(),sizeof(int16_t),size,stdin)!=(size_t)size)return 3;
 // Five fractional phases, 63-tap low-pass at 4.45 kHz, 24 -> 10 kHz.
 double kernel[5][63];const double pi=std::acos(-1.0);
 for(int p=0;p<5;p++){double sum=0;
  for(int k=0;k<63;k++){
   double x=k-31-p/5.,fc=4450./24000.;
   kernel[p][k]=(std::abs(x)<1e-12?2*fc:std::sin(2*pi*fc*x)/(pi*x))*(.5-.5*std::cos(2*pi*k/62));
   sum+=kernel[p][k];
  }for(double &v:kernel[p])v/=sum;
 }
 for(size_t j=0;j<pcm.size();j++){
  int at=int(j)*12/5,phase=int(j)*12%5;double value=0;
  for(int k=0;k<63;k++){int i=at+k-31;if(i>=0&&i<size)value+=kernel[phase][k]*raw[i];}
  pcm[j]=int16_t(std::fmax(-32768,std::fmin(32767,std::round(value))));
 }
 return decodeSlot(pcm.data(),ft4?LocalMode::ft4:LocalMode::ft8,0,0,output)?0:4;
}

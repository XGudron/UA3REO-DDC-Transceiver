#ifdef _WIN32
#include <io.h>
#include <fcntl.h>
#endif
// WolfLink PCM interface to the GPL Olivia modem by Pawel Jalocha.
#include "pj_mfsk.h"
#include <algorithm>
#include <cmath>
#include <string>
#include <vector>

template<class T> void configure(T &modem,int tones,int width) {
    modem.Default();
    modem.Tones=tones;
    modem.Bandwidth=width;
    modem.SampleRate=8000;
    modem.FirstCarrierMultiplier=(1500.0-width*(1.0-0.5/tones)/2)/500;
    modem.Reverse=0;
}

void emit(MFSK_Receiver<double> &rx) {
    uint8_t c;
    while(rx.GetChar(c)>0)
        if((c>=32 && c<127) || c==10 || c==13) putchar(c);
    fflush(stdout);
}

int main(int argc,char **argv) {
#ifdef _WIN32
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
#endif

    if(argc!=4) return 2;
    int tones=atoi(argv[2]),width=atoi(argv[3]);
    if(!((tones==8 && width==250)||(tones==16 && width==500)||(tones==32 && width==1000))) return 2;
    if(std::string(argv[1])=="rx") {
        MFSK_Receiver<double> rx;
        configure(rx,tones,width);
        if(rx.Preset()<0) return 3;
        int16_t pcm[512]; double block[256]; size_t n;
        while((n=fread(pcm,2,512,stdin))) {
            for(size_t i=0;i<n/2;++i) block[i]=(pcm[2*i]+pcm[2*i+1])/65536.;
            rx.Process(block,n/2);
            emit(rx);
        }
        rx.Flush();emit(rx);return 0;
    }
    if(std::string(argv[1])!="tx") return 2;
    MFSK_Transmitter<double> tx;
    configure(tx,tones,width);
    if(tx.Preset()<0) return 3;
    std::string message(2*tx.BitsPerSymbol,0);
    int c;
    while((c=getchar())!=EOF && message.size()<600) message.push_back(c&127);
    message.append(2*tx.BitsPerSymbol,0);
    std::vector<double> samples(tx.MaxOutputLen);
    std::vector<int16_t> pcm(2*tx.MaxOutputLen);
    size_t pos=0;int16_t previous=0;
    tx.Start();
    do {
        while(pos<message.size() && tx.GetReadReady()<16) tx.PutChar(message[pos++]);
        if(pos==message.size()) tx.Stop();
        int n=tx.Output(samples.data());
        if(n<0 || static_cast<size_t>(n)>samples.size()) return 4;
        for(int i=0;i<n;++i) {
            int16_t current=std::isfinite(samples[i])?std::lround(22000*std::clamp(samples[i],-1.,1.)):0;
            pcm[2*i]=(previous+current)/2;pcm[2*i+1]=current;previous=current;
        }
        if(fwrite(pcm.data(),2,2*n,stdout)!=static_cast<size_t>(2*n)) return 5;
    } while(tx.Running());
    return 0;
}

#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <assert.h>
#include <limits.h>
int dto_rescale_exact(int64_t,int,int,int64_t*);
static unsigned long long accepted,denied;
static void verify(int64_t n,int f,int t) {
    int64_t out=77,back=77;
    int ok=f>=0 && f<=18 && t>=0 && t<=18;
    __int128 x=n, p=1;
    if(ok){
        int gap=f<t?t-f:f-t;
        for(int i=0;i<gap;i++)p*=10;
        if(f<t)x*=p;
        else if(f>t){ if(x%p)ok=0; x/=p; }
        if(x<INT64_MIN||x>INT64_MAX)ok=0;
    }
    assert(dto_rescale_exact(n,f,t,&out)==ok);
    if(ok){assert(out==(int64_t)x);assert(dto_rescale_exact(out,t,f,&back)&&back==n);accepted++;}
    else{assert(out==77);denied++;}
}
int main(void){
    const int64_t base[]={INT64_MIN,INT64_MIN+1,INT64_MAX,INT64_MAX-1,INT64_MIN/10,INT64_MIN/10-1,INT64_MAX/10,INT64_MAX/10+1,-100,-10,-1,0,1,10,100};
    for(size_t k=0;k<sizeof base/sizeof *base;k++)for(int f=-1;f<=19;f++)for(int t=-1;t<=19;t++)verify(base[k],f,t);
    for(int64_t n=-512;n<=512;n++)for(int f=0;f<=18;f++)for(int t=0;t<=18;t++)verify(n,f,t);
    uint64_t s=UINT64_C(0x243f6a8885a308d3);
    for(unsigned i=0;i<50000;i++){s^=s<<13;s^=s>>7;s^=s<<17;int64_t n=s<=INT64_MAX?(int64_t)s:-1-(int64_t)(UINT64_MAX-s);verify(n,(int)(s%19),(int)((s>>32)%19));}
    assert(!dto_rescale_exact(0,0,0,NULL));
    printf("RESCALE_PASS accepted=%llu denied=%llu total=%llu\n",accepted,denied,accepted+denied);
}

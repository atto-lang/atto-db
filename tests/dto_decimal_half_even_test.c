#include <stdint.h>
#include <inttypes.h>
#include <limits.h>
#include <stddef.h>
#include <stdio.h>
#include <assert.h>
int dto_round_half_even_i64(int64_t,int,int,int64_t*);
static unsigned long long cases;
static void verify(int64_t n,int f,int t){
    int64_t out=17;
    int ok=f>=0&&f<=18&&t>=0&&t<=f;
    assert(dto_round_half_even_i64(n,f,t,&out)==ok);
    if(!ok){assert(out==17);cases++;return;}
    __int128 d=1;for(int k=t;k<f;k++)d*=10;
    /* Independent signed floor decomposition and exact distance comparison. */
    __int128 q=(__int128)n/d,r=(__int128)n%d;
    if(r<0){q--;r+=d;}
    __int128 a=r,b=d-r;
    __int128 expected=(b<a||(b==a&&q%2!=0))?q+1:q;
    assert(out==(int64_t)expected);
    assert(((__int128)out*d-n)*2<=d&&((__int128)n-out*d)*2<=d);
    if(f!=t&&r*2==d)assert(out%2==0);
    cases++;
}
int main(void){
    const int64_t base[]={INT64_MIN,INT64_MIN+1,INT64_MAX,INT64_MAX-1,-251,-250,-249,-150,-50,-15,-5,-1,0,1,5,15,50,150,249,250,251};
    for(size_t i=0;i<sizeof base/sizeof *base;i++)for(int f=-1;f<=19;f++)for(int t=-1;t<=19;t++)verify(base[i],f,t);
    for(int64_t n=-512;n<=512;n++)for(int f=0;f<=18;f++)for(int t=0;t<=f;t++)verify(n,f,t);
    uint64_t state=UINT64_C(0x243f6a8885a308d3);
    for(unsigned i=0;i<50000;i++){state^=state<<13;state^=state>>7;state^=state<<17;int64_t n=state<=INT64_MAX?(int64_t)state:-1-(int64_t)(UINT64_MAX-state);int f=(int)(state%19);verify(n,f,(int)((state>>32)%(uint64_t)(f+1)));}
    int64_t out=0;assert(dto_round_half_even_i64(149,2,0,&out)&&out==1); /* double rounding would produce 2 */
    assert(!dto_round_half_even_i64(0,0,0,NULL));
    printf("HALF_EVEN_PASS cases=%llu\n",cases);
}

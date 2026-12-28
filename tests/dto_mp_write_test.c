#include <stdint.h>
#include <inttypes.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>

size_t dto_mp_write(uint8_t*,size_t,size_t,int64_t,int64_t);
static unsigned nibble(char c) {
    assert((c>='0'&&c<='9')||(c>='a'&&c<='f'));
    return c<='9'?(unsigned)(c-'0'):(unsigned)(c-'a'+10);
}
int main(int argc, char **argv) {
    assert(argc==2);
    FILE *file=fopen(argv[1],"r"); assert(file);
    char line[512]; size_t vectors=0, cases=0;
    while(fgets(line,sizeof line,file)) {
        char *name=strtok(line,"\t"), *a=strtok(NULL,"\t"), *b=strtok(NULL,"\t");
        char *json=strtok(NULL,"\t"), *hex=strtok(NULL,"\r\n");
        assert(name&&a&&b&&json&&hex);
        int64_t x=strtoimax(a,NULL,10),y=strtoimax(b,NULL,10);
        size_t len=strlen(hex)/2; assert(strlen(hex)==2*len&&len<=38);
        uint8_t expected[38];
        for(size_t i=0;i<len;++i) expected[i]=(uint8_t)(16*nibble(hex[2*i])+nibble(hex[2*i+1]));
        for(size_t cap=0;cap<=48;++cap) for(size_t pos=0;pos<=49;++pos) {
            uint8_t buf[64], oracle[64];
            memset(buf,0xa5,sizeof buf); memset(oracle,0xa5,sizeof oracle);
            size_t ok=pos<=cap&&len<=cap-pos;
            if(ok) memcpy(oracle+pos,expected,len);
            size_t result=dto_mp_write(buf,cap,pos,x,y);
            assert(result==(ok?len:0)); assert(memcmp(buf,oracle,sizeof buf)==0);
            ++cases;
        }
        uint8_t buf[64]; memset(buf,0xa5,sizeof buf);
        assert(dto_mp_write(buf,64,SIZE_MAX,x,y)==0);
        for(size_t i=0;i<sizeof buf;++i) assert(buf[i]==0xa5);
        assert(dto_mp_write(NULL,64,0,x,y)==0);
        ++vectors;
    }
    fclose(file); assert(vectors==12&&cases==29400);
    printf("DTO_CONTIGUOUS_HOST_PASS vectors=%zu cases=%zu\n",vectors,cases);
}

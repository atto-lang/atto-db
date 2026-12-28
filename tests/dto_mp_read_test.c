#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <inttypes.h>
#include <assert.h>
struct dto_row { int64_t account_id,balance; };
int dto_mp_read(const uint8_t*,size_t,struct dto_row*);
size_t dto_mp_write(uint8_t*,size_t,size_t,int64_t,int64_t);
static unsigned nib(char c) { assert((c>='0'&&c<='9')||(c>='a'&&c<='f'));return c<='9'?(unsigned)(c-'0'):(unsigned)(c-'a'+10); }
static int check(const uint8_t *buf,size_t len) {
    struct dto_row out={INT64_C(123456789),-INT64_C(987654321)};
    int ok=dto_mp_read(buf,len,&out);
    if(!ok) {assert(out.account_id==123456789&&out.balance==-987654321);return 0;}
    uint8_t regenerated[38];
    assert(dto_mp_write(regenerated,sizeof regenerated,0,out.account_id,out.balance)==len);
    assert(memcmp(buf,regenerated,len)==0);
    return 1;
}
int main(int argc,char **argv) {
    assert(argc==2);
    FILE *f=fopen(argv[1],"r");assert(f);
    char line[512];size_t vectors=0,mutations=0,accepted=0,refused=0,truncations=0;
    while(fgets(line,sizeof line,f)) {
        char *name=strtok(line,"\t"),*a=strtok(NULL,"\t"),*b=strtok(NULL,"\t");
        char *json=strtok(NULL,"\t"),*hex=strtok(NULL,"\r\n");
        assert(name&&a&&b&&json&&hex);
        size_t len=strlen(hex)/2;assert(len<=38&&strlen(hex)==2*len);
        uint8_t raw[39];for(size_t i=0;i<len;++i)raw[i]=(uint8_t)(16*nib(hex[2*i])+nib(hex[2*i+1]));
        struct dto_row out={0,0};
        assert(dto_mp_read(raw,len,&out));
        assert(out.account_id==strtoimax(a,NULL,10)&&out.balance==strtoimax(b,NULL,10));
        for(size_t i=0;i<len;++i) {
            uint8_t *short_input=malloc(i ? i : 1);
            assert(short_input);
            memcpy(short_input,raw,i);
            assert(!check(short_input,i));
            free(short_input);
            ++truncations;
        }
        raw[len]=0;assert(!check(raw,len+1));
        uint8_t *exact=malloc(len);assert(exact);memcpy(exact,raw,len);
        assert(check(exact,len));free(exact);
        for(size_t i=0;i<len;++i) {
            uint8_t old=raw[i];
            for(unsigned v=0;v<256;++v) {
                if(v==old) continue;
                raw[i]=(uint8_t)v;
                if(check(raw,len))++accepted;else ++refused;
                ++mutations;
            }
            raw[i]=old;
        }
        ++vectors;
    }
    fclose(f);assert(vectors==12&&mutations==82620&&truncations==324);
    assert(accepted+refused==mutations&&accepted&&refused);
    assert(!check(NULL,22));
    assert(!dto_mp_read((const uint8_t *)"",0,NULL));
    printf("DTO_DECODER_PHYSICAL_HOST_PASS vectors=%zu mutations=%zu accepted=%zu refused=%zu truncations=%zu\n",vectors,mutations,accepted,refused,truncations);
}

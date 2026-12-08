#include "sqlite_local_store.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>
int main(void){
 atto_sqlite_store *s=NULL;
 assert(atto_sqlite_open_memory_limited(1,&s)==ATTO_SQLITE_BACKPRESSURE && s==NULL);
 assert(atto_sqlite_open_memory_limited(64,&s)==ATTO_SQLITE_OK && s);
 assert(atto_sqlite_set_memory_page_limit(s,1)==ATTO_SQLITE_BACKPRESSURE);
 unsigned char d[32]={0};void *big=calloc(1,1048576);assert(big);
 atto_sqlite_result r=atto_sqlite_put(s,"large",d,"key",0,big,1048576);
 free(big);assert(r.status!=ATTO_SQLITE_OK && r.status!=ATTO_SQLITE_REPLAYED);
 int64_t version=0;void *payload=NULL;size_t length=0;
 assert(atto_sqlite_get(s,"key",&version,&payload,&length)==ATTO_SQLITE_NOT_FOUND);
 const char small[]="ok";r=atto_sqlite_put(s,"small",d,"key",0,small,2);
 assert(r.status==ATTO_SQLITE_OK && r.version==1);
 assert(atto_sqlite_get(s,"key",&version,&payload,&length)==ATTO_SQLITE_OK && version==1 && length==2 && !memcmp(payload,small,2));
 atto_sqlite_free(payload);atto_sqlite_close(s);return 0;
}

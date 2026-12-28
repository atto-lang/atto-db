#include <jni.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "sqlite_owned_gate.h"
#define MAX_TEXT 4096
#define MAX_PAYLOAD (1<<20)
typedef struct { atto_sqlite_gate *gate; atto_sqlite_owner owner; } java_host;
/* Only the trusted Java wrapper can supply handles. No array pin survives a DB call. */
static unsigned char *copy(JNIEnv *env,jbyteArray input,jsize max,int text,jsize *length) {
 if(!input)return NULL;
 jsize n=(*env)->GetArrayLength(env,input);
 if(n<0||n>max||(text&&!n))return NULL;
 unsigned char *p=malloc((size_t)n+1);if(!p)return NULL;
 if(n)(*env)->GetByteArrayRegion(env,input,0,n,(jbyte*)p);
 if((*env)->ExceptionCheck(env)||(text&&memchr(p,0,(size_t)n))){free(p);return NULL;}
 p[n]=0;*length=n;return p;
}
JNIEXPORT jlong JNICALL Java_dev_oreslang_runtime_SqliteFencedHostV1_openNative(JNIEnv *env,jclass cls,jbyteArray path,jlong tenant,jlong actor,jlong epoch,jlong issuer,jlong gate){
 (void)cls;jsize n=0;
 if(tenant<=0||actor<=0||epoch<=0||issuer<=0||gate<=0)return 0;
 unsigned char *p=copy(env,path,MAX_TEXT,1,&n);if(!p)return 0;
 java_host *h=calloc(1,sizeof(*h));if(!h){free(p);return 0;}
 h->owner=(atto_sqlite_owner){(uint64_t)tenant,(uint64_t)actor,(uint64_t)epoch,(uint64_t)issuer};
 atto_gate_status rc=atto_gate_open(h->owner,(uint64_t)gate,(const char*)p,&h->gate);free(p);
 if(rc!=GATE_OK){free(h);return 0;}
 return (jlong)(uintptr_t)h;
}
JNIEXPORT jint JNICALL Java_dev_oreslang_runtime_SqliteFencedHostV1_putNative(JNIEnv *env,jclass cls,jlong handle,jbyteArray id,jbyteArray digest,jbyteArray key,jlong expected,jbyteArray payload,jlong count,jlong bytes){
 (void)cls;java_host *h=(java_host*)(uintptr_t)handle;
 jsize ni=0,nd=0,nk=0,np=0;unsigned char *i=NULL,*d=NULL,*k=NULL,*p=NULL;
 atto_gate_status status=GATE_INVALID;atto_sqlite_result result={ATTO_SQLITE_INVALID,0,0};
 if(!h||expected<0||count<=0||bytes<=0)goto done;
 i=copy(env,id,MAX_TEXT,1,&ni);if(!i)goto done;
 d=copy(env,digest,32,0,&nd);if(!d||nd!=32)goto done;
 k=copy(env,key,MAX_TEXT,1,&nk);if(!k)goto done;
 p=copy(env,payload,MAX_PAYLOAD,0,&np);if(!p)goto done;
 status=atto_gate_put(h->gate,h->owner,(const char*)i,d,(const char*)k,(int64_t)expected,p,(size_t)np,(int64_t)count,(int64_t)bytes,&result);
 done:free(i);free(d);free(k);free(p);return ((jint)status<<16)|(jint)result.status;
}
JNIEXPORT jboolean JNICALL Java_dev_oreslang_runtime_SqliteFencedHostV1_closeNative(JNIEnv *env,jclass cls,jlong handle){
 (void)env;(void)cls;java_host *h=(java_host*)(uintptr_t)handle;if(!h)return JNI_FALSE;
 atto_gate_status s=atto_gate_retire(h->gate,h->owner);if(s!=GATE_OK&&s!=GATE_RETIRED)return JNI_FALSE;
 if(atto_gate_destroy(&h->gate,h->owner)!=GATE_OK)return JNI_FALSE;
 free(h);return JNI_TRUE;
}

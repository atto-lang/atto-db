#define _POSIX_C_SOURCE 200809L
#include "sqlite_local_store.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
int main(void){
 char p[]="/tmp/atto-sqlite-XXXXXX";int fd=mkstemp(p);assert(fd>=0);close(fd);
 const uint8_t a[32]={1,2,3},b[32]={4,5,6};atto_sqlite_store*s=0;
 assert(atto_sqlite_open(p,&s)==ATTO_SQLITE_OK);
 atto_sqlite_result r=atto_sqlite_put(s,"op1",a,"doc",0,"one",4);assert(r.status==ATTO_SQLITE_OK&&r.version==1&&r.change_sequence==1);
 r=atto_sqlite_put(s,"op1",a,"doc",0,"one",4);assert(r.status==ATTO_SQLITE_REPLAYED&&r.version==1&&r.change_sequence==1);
 assert(atto_sqlite_put(s,"op1",a,"other",0,"one",4).status==ATTO_SQLITE_ID_COLLISION);
 assert(atto_sqlite_put(s,"op1",a,"doc",1,"one",4).status==ATTO_SQLITE_ID_COLLISION);
 assert(atto_sqlite_put(s,"op1",a,"doc",0,"bad",4).status==ATTO_SQLITE_ID_COLLISION);
 r=atto_sqlite_put(s,"op1",b,"doc",0,"one",4);assert(r.status==ATTO_SQLITE_ID_COLLISION);
 int64_t read_version=0;void *read_payload=0;size_t read_length=0;
 assert(atto_sqlite_get(s,"doc",&read_version,&read_payload,&read_length)==ATTO_SQLITE_OK);
 assert(read_version==1&&read_length==4&&memcmp(read_payload,"one",4)==0);atto_sqlite_free(read_payload);
 atto_sqlite_outbox_event event;assert(atto_sqlite_next_outbox(s,&event)==ATTO_SQLITE_OK);
 assert(strcmp(event.operation_id,"op1")==0&&strcmp(event.record_key,"doc")==0&&event.version==1&&event.payload_length==4);
 atto_sqlite_free_outbox_event(&event);
 r=atto_sqlite_put(s,"op2",b,"doc",0,"two",4);assert(r.status==ATTO_SQLITE_CONFLICT);
 assert(atto_sqlite_ack_outbox(s,"op1",a)==ATTO_SQLITE_OK);
 assert(atto_sqlite_ack_outbox(s,"missing",a)==ATTO_SQLITE_NOT_FOUND);
 assert(atto_sqlite_ack_outbox(s,"op1",b)==ATTO_SQLITE_ID_COLLISION);
 assert(atto_sqlite_ack_outbox(s,"op1",a)==ATTO_SQLITE_REPLAYED);
 int64_t c=-1;assert(atto_sqlite_get_remote_cursor(s,&c)==ATTO_SQLITE_OK&&c==0);
 r=atto_sqlite_apply_remote(s,2,"r2",b,"remote",1,"x",2);assert(r.status==ATTO_SQLITE_GAP&&r.change_sequence==1);
 r=atto_sqlite_apply_remote(s,1,"r1",a,"remote",1,"value",6);assert(r.status==ATTO_SQLITE_OK);
 r=atto_sqlite_apply_remote(s,1,"r1",a,"remote",1,"value",6);assert(r.status==ATTO_SQLITE_REPLAYED);
 r=atto_sqlite_apply_remote(s,1,"r1",b,"remote",1,"value",6);assert(r.status==ATTO_SQLITE_ID_COLLISION);
 assert(atto_sqlite_apply_remote(s,1,"r1",a,"other",1,"value",6).status==ATTO_SQLITE_ID_COLLISION);
 assert(atto_sqlite_apply_remote(s,1,"r1",a,"remote",2,"value",6).status==ATTO_SQLITE_ID_COLLISION);
 atto_sqlite_close(s);assert(atto_sqlite_open(p,&s)==ATTO_SQLITE_OK);
 assert(atto_sqlite_get_remote_cursor(s,&c)==ATTO_SQLITE_OK&&c==1);
atto_sqlite_snapshot_row snap_rows[1]={{"snap-doc",7,"snapshot",9}};
 assert(atto_sqlite_install_snapshot(s,12,snap_rows,1)==ATTO_SQLITE_OK);
 assert(atto_sqlite_get_remote_cursor(s,&c)==ATTO_SQLITE_OK&&c==12);
 int64_t rv=0;void *rb=0;size_t rn=0;
 assert(atto_sqlite_get_remote(s,"snap-doc",&rv,&rb,&rn)==ATTO_SQLITE_OK);
 assert(rv==7&&rn==9&&memcmp(rb,"snapshot",9)==0);atto_sqlite_free(rb);
 assert(atto_sqlite_get(s,"doc",&read_version,&read_payload,&read_length)==ATTO_SQLITE_OK);
 assert(read_version==1&&read_length==4&&memcmp(read_payload,"one",4)==0);atto_sqlite_free(read_payload);
 assert(atto_sqlite_install_snapshot(s,11,NULL,0)==ATTO_SQLITE_GAP);
 assert(atto_sqlite_get_remote_cursor(s,&c)==ATTO_SQLITE_OK&&c==12);
 assert(atto_sqlite_install_snapshot(s,13,NULL,0)==ATTO_SQLITE_OK);
 assert(atto_sqlite_get_remote(s,"snap-doc",&rv,&rb,&rn)==ATTO_SQLITE_NOT_FOUND);

 r=atto_sqlite_put(s,"op1",a,"doc",0,"one",4);assert(r.status==ATTO_SQLITE_REPLAYED);
 atto_sqlite_close(s);unlink(p);
 assert(atto_sqlite_open_memory(&s)==ATTO_SQLITE_OK);
 assert(atto_sqlite_put(s,"empty",a,"empty",0,NULL,0).status==ATTO_SQLITE_OK);
 assert(atto_sqlite_put(s,"empty",a,"empty",0,NULL,0).status==ATTO_SQLITE_REPLAYED);
 assert(atto_sqlite_get(s,"empty",&read_version,&read_payload,&read_length)==ATTO_SQLITE_OK);
 assert(read_version==1&&read_length==0);atto_sqlite_free(read_payload);
 assert(atto_sqlite_apply_remote(s,1,"empty-remote",b,"empty",1,NULL,0).status==ATTO_SQLITE_OK);
 assert(atto_sqlite_get_remote(s,"empty",&rv,&rb,&rn)==ATTO_SQLITE_OK&&rn==0);atto_sqlite_free(rb);
 assert(atto_sqlite_install_snapshot(s,INT64_MAX,NULL,0)==ATTO_SQLITE_OK);
 assert(atto_sqlite_apply_remote(s,INT64_MAX,"overflow",a,"other",1,NULL,0).status==ATTO_SQLITE_GAP);
 assert(atto_sqlite_get_remote_cursor(s,&c)==ATTO_SQLITE_OK&&c==INT64_MAX);
 char snap_path[]="/tmp/atto-snapshot-XXXXXX";fd=mkstemp(snap_path);assert(fd>=0);close(fd);
 atto_sqlite_store*disk=0;assert(atto_sqlite_open(snap_path,&disk)==ATTO_SQLITE_OK);
 assert(atto_sqlite_snapshot_to_disk(s,s,10000)==ATTO_SQLITE_INVALID);
 assert(atto_sqlite_snapshot_to_disk(s,disk,0)==ATTO_SQLITE_INVALID);
 assert(atto_sqlite_snapshot_to_disk(s,disk,10000)==ATTO_SQLITE_OK);
 assert(atto_sqlite_put(s,"new",b,"empty",1,"changed",7).status==ATTO_SQLITE_OK);
 assert(atto_sqlite_snapshot_to_disk(s,disk,1)==ATTO_SQLITE_BACKPRESSURE);
 atto_sqlite_close(disk);assert(atto_sqlite_open(snap_path,&disk)==ATTO_SQLITE_OK);
 assert(atto_sqlite_get(disk,"empty",&read_version,&read_payload,&read_length)==ATTO_SQLITE_OK);
 assert(read_version==1&&read_length==0);atto_sqlite_free(read_payload);
 assert(atto_sqlite_get_remote_cursor(disk,&c)==ATTO_SQLITE_OK&&c==INT64_MAX);
 assert(atto_sqlite_next_outbox(disk,&event)==ATTO_SQLITE_OK&&strcmp(event.operation_id,"empty")==0);
 atto_sqlite_free_outbox_event(&event);
 assert(atto_sqlite_snapshot_to_disk(s,disk,10000)==ATTO_SQLITE_OK);
 atto_sqlite_close(disk);assert(atto_sqlite_open(snap_path,&disk)==ATTO_SQLITE_OK);
 assert(atto_sqlite_get(disk,"empty",&read_version,&read_payload,&read_length)==ATTO_SQLITE_OK);
 assert(read_version==2&&read_length==7&&!memcmp(read_payload,"changed",7));atto_sqlite_free(read_payload);
 atto_sqlite_close(disk);unlink(snap_path);
 atto_sqlite_close(s);
 assert(atto_sqlite_open_memory(&s)==ATTO_SQLITE_OK);
 assert(atto_sqlite_get(s,"empty",&read_version,&read_payload,&read_length)==ATTO_SQLITE_NOT_FOUND);
 assert(atto_sqlite_put_bounded(s,"first",a,"k",0,"a",1,0).status==ATTO_SQLITE_INVALID);
 assert(atto_sqlite_put_bounded(s,"first",a,"k",0,"a",1,1).status==ATTO_SQLITE_OK);
 assert(atto_sqlite_put_bounded(s,"first",a,"k",0,"a",1,1).status==ATTO_SQLITE_REPLAYED);
 assert(atto_sqlite_put_bounded(s,"second",b,"k",1,"b",1,1).status==ATTO_SQLITE_BACKPRESSURE);
 assert(atto_sqlite_get(s,"k",&read_version,&read_payload,&read_length)==ATTO_SQLITE_OK);
 assert(read_version==1&&read_length==1&&!memcmp(read_payload,"a",1));atto_sqlite_free(read_payload);
 assert(atto_sqlite_ack_outbox(s,"first",a)==ATTO_SQLITE_OK);
 assert(atto_sqlite_put_bounded(s,"second",b,"k",1,"b",1,1).status==ATTO_SQLITE_OK);
 atto_sqlite_close(s);puts("PASS SQLite local store: atomic outbox, receipt replay, CAS, inbox cursor, reopen");return 0;
}
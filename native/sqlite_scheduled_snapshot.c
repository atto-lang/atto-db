#include "sqlite_scheduled_snapshot.h"
#include <stdlib.h>
struct atto_sqlite_snapshot_driver {
 atto_sqlite_store *disk,*memory;
 atto_sqlite_snapshot_policy p;
 uint64_t now,committed,durable,dirty_since,retry_at,delay;
 int uncertain;
};
static uint64_t sat_add(uint64_t a,uint64_t b){return a>UINT64_MAX-b?UINT64_MAX:a+b;}
static int valid(atto_sqlite_snapshot_policy p){
 return p.interval&&p.threshold&&p.retry_base&&p.retry_cap>=p.retry_base&&p.max_pages>0&&p.max_bytes;
}
atto_sqlite_status atto_snapshot_driver_open(const char *path,atto_sqlite_snapshot_policy p,uint64_t now,atto_sqlite_snapshot_driver **out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=NULL;
 if(!path||!*path||!valid(p)||now==UINT64_MAX)return ATTO_SQLITE_INVALID;
 atto_sqlite_snapshot_driver *d=calloc(1,sizeof(*d));
 if(!d)return ATTO_SQLITE_ERROR;
 d->p=p;d->now=now;d->delay=p.retry_base;
 atto_sqlite_status s=atto_sqlite_open(path,&d->disk);
 if(s==ATTO_SQLITE_OK)s=atto_sqlite_restore_memory_limited(d->disk,p.max_pages,p.max_bytes,&d->memory);
 if(s!=ATTO_SQLITE_OK){atto_snapshot_driver_close(d);return s;}
 *out=d;return ATTO_SQLITE_OK;
}
atto_sqlite_result atto_snapshot_driver_put(atto_sqlite_snapshot_driver*d,uint64_t now,const char*id,const uint8_t digest[32],const char*key,int64_t expected,const void*data,size_t bytes){
 atto_sqlite_result r={ATTO_SQLITE_INVALID,0,0};
 if(!d||now<d->now)return r;
 if(d->uncertain){r.status=ATTO_SQLITE_UNKNOWN;return r;}
 /* Preflight counter before the mutation; exhausted clocks must not accept new dirty work. */
 if(now==UINT64_MAX||d->committed==UINT64_MAX){r.status=ATTO_SQLITE_BACKPRESSURE;return r;}
 d->now=now;
 r=atto_sqlite_put(d->memory,id,digest,key,expected,data,bytes);
 if(r.status==ATTO_SQLITE_OK){
  if(d->committed==d->durable)d->dirty_since=now;
  d->committed++;
 }else if(r.status==ATTO_SQLITE_UNKNOWN)d->uncertain=1;
 return r;
}
atto_snapshot_tick atto_snapshot_driver_tick(atto_sqlite_snapshot_driver*d,uint64_t now,int force,int copy_pages){
 if(!d||now<d->now||copy_pages<=0||(force!=0&&force!=1))return SNAP_INVALID;
 if(d->uncertain)return SNAP_UNKNOWN;
 if(now==UINT64_MAX)return SNAP_EXHAUSTED;
 d->now=now;
 if(d->committed==d->durable)return SNAP_CLEAN;
 /* Force bypasses the normal dirty threshold, never retry backoff. */
 if(now<d->retry_at)return SNAP_BACKOFF;
 if(!force&&d->committed-d->durable<d->p.threshold&&now-d->dirty_since<d->p.interval)return SNAP_NOT_DUE;
 /* Serialized caller: no new write may interleave between capture and credit.
  * The existing SQLite backup transaction provides atomic disk replacement. */
 uint64_t cut=d->committed;
 atto_sqlite_status s=atto_sqlite_snapshot_to_disk(d->memory,d->disk,copy_pages);
 if(s==ATTO_SQLITE_OK){d->durable=cut;d->retry_at=0;d->delay=d->p.retry_base;return SNAP_PUBLISHED;}
 if(s==ATTO_SQLITE_UNKNOWN){d->uncertain=1;return SNAP_UNKNOWN;}
 if(s!=ATTO_SQLITE_BACKPRESSURE)return SNAP_ERROR;
 d->retry_at=sat_add(now,d->delay);
 d->delay=d->delay>d->p.retry_cap/2?d->p.retry_cap:d->delay*2;
 return SNAP_RETRY;
}
atto_sqlite_status atto_snapshot_driver_progress(const atto_sqlite_snapshot_driver*d,atto_snapshot_progress*out){
 if(!d||!out)return ATTO_SQLITE_INVALID;
 *out=(atto_snapshot_progress){d->committed,d->durable,d->now,d->retry_at,d->uncertain};return ATTO_SQLITE_OK;
}
void atto_snapshot_driver_close(atto_sqlite_snapshot_driver*d){
 if(d){atto_sqlite_close(d->memory);atto_sqlite_close(d->disk);free(d);}
}

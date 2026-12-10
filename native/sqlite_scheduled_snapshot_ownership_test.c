#define _POSIX_C_SOURCE 200809L
#include "sqlite_scheduled_snapshot.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <signal.h>
#include <unistd.h>
static const atto_sqlite_snapshot_policy p={10,2,3,8,128,128*4096};
static int open_owned(const char*path,atto_sqlite_snapshot_driver**out){return atto_snapshot_driver_open_exclusive(path,p,0,out);}
static void path_join(char*out,size_t cap,const char*dir,const char*name){int n=snprintf(out,cap,"%s/%s",dir,name);assert(n>0&&(size_t)n<cap);}
int main(void){
 char dir[]="/tmp/atto-owned-snapshot-XXXXXX";assert(mkdtemp(dir));
 char path[512],alias[512],other[512],linkpath[512],side[512];
 path_join(path,sizeof path,dir,"db");path_join(alias,sizeof alias,dir,"./db");
 path_join(other,sizeof other,dir,"other");path_join(linkpath,sizeof linkpath,dir,"hard");
 path_join(side,sizeof side,dir,"db-wal");
 atto_sqlite_snapshot_driver*a=NULL,*b=NULL;
 assert(open_owned(path,&a)==ATTO_SQLITE_OK&&a);
 assert(open_owned(alias,&b)==ATTO_SQLITE_BACKPRESSURE&&!b);
 assert(open_owned(other,&b)==ATTO_SQLITE_BACKPRESSURE&&!b);
 assert(atto_snapshot_driver_begin_shutdown(a,0)==ATTO_SQLITE_OK);
 assert(atto_snapshot_driver_finish_shutdown(&a)==ATTO_SQLITE_OK&&!a);
 assert(open_owned(alias,&b)==ATTO_SQLITE_OK&&b);atto_snapshot_driver_close(b);b=NULL;
 assert(link(path,linkpath)==0);
 assert(open_owned(path,&b)==ATTO_SQLITE_INVALID&&!b);assert(unlink(linkpath)==0);
 assert(symlink(path,linkpath)==0);
 assert(open_owned(linkpath,&b)==ATTO_SQLITE_INVALID&&!b);assert(unlink(linkpath)==0);
 assert(symlink(path,side)==0);
 assert(open_owned(path,&b)==ATTO_SQLITE_INVALID&&!b);assert(unlink(side)==0);
 assert(chmod(dir,0755)==0);assert(open_owned(path,&b)==ATTO_SQLITE_INVALID&&!b);
 assert(chmod(dir,0700)==0);
 /* Fork BEFORE acquiring a live driver: child independently owns the lock. */
 for(int i=0;i<16;i++){
  int ready[2];assert(pipe(ready)==0);
  pid_t pid=fork();assert(pid>=0);
  if(pid==0){
   close(ready[0]);atto_sqlite_snapshot_driver*d=NULL;
   if(open_owned(path,&d)!=ATTO_SQLITE_OK)_exit(20);
   if(write(ready[1],"x",1)!=1)_exit(21);
   for(;;)pause();
  }
  close(ready[1]);char ch;assert(read(ready[0],&ch,1)==1&&ch=='x');close(ready[0]);
  assert(open_owned(alias,&b)==ATTO_SQLITE_BACKPRESSURE&&!b);
  assert(kill(pid,SIGKILL)==0);int status;assert(waitpid(pid,&status,0)==pid&&WIFSIGNALED(status));
  assert(open_owned(path,&b)==ATTO_SQLITE_OK&&b);atto_snapshot_driver_close(b);b=NULL;
 }
 assert(unlink(path)==0);assert(rmdir(dir)==0);
 puts("exclusive snapshot ownership: alias, hardlink, symlink, private directory and 16 process-death transfers passed");
}

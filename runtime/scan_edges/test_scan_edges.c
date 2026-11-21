#include "scan_edges.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static uint32_t seed=0x135723u;
static uint32_t next(void){seed=seed*1664525u+1013904223u;return seed;}
static void check(const int32_t e[3],const int32_t dx[3],const int32_t dy[3],unsigned width,unsigned height)
{
    ScanEdges scan;unsigned y,x,i;int32_t left,right;
    assert(scan_edges_prepare(e,dx,dy,width,height,&scan)==SCAN_OK);
    for(y=0;y<height;y++) {
        assert(scan_edges_next(&scan,&left,&right)==SCAN_OK && left>=0 && left<=right && right<=(int32_t)width);
        for(x=0;x<width;x++) {
            int inside=1;
            for(i=0;i<3;i++)if((int64_t)e[i]+(int64_t)dx[i]*x+(int64_t)dy[i]*y<0)inside=0;
            assert(inside==((int32_t)x>=left && (int32_t)x<right));
        }
    }
    left=123;right=456;assert(scan_edges_next(&scan,&left,&right)==SCAN_DONE && left==123 && right==456);
}
int main(void)
{
    unsigned n,i;ScanEdges scan,before;int32_t e[3]={1,2,3},dx[3]={0,1,-1},dy[3]={0,0,0};
    memset(&scan,0xa5,sizeof(scan));before=scan;dx[0]=INT32_MIN;
    assert(scan_edges_prepare(e,dx,dy,32,16,&scan)==SCAN_RANGE && !memcmp(&scan,&before,sizeof(scan)));dx[0]=0;
    assert(scan_edges_prepare(e,dx,dy,0,16,&scan)==SCAN_INVALID && !memcmp(&scan,&before,sizeof(scan)));
    for(n=0;n<30000;n++) {
        unsigned width=1+next()%32,height=1+next()%16;
        for(i=0;i<3;i++){e[i]=(int32_t)(next()%257)-128;dx[i]=(int32_t)(next()%33)-16;dy[i]=(int32_t)(next()%33)-16;}
        check(e,dx,dy,width,height);
    }
    for(n=0;n<10000;n++) {
        unsigned width=1+next()%8,height=1+next()%8;int valid=1;
        for(i=0;i<3;i++) {
            uint32_t bits=next();e[i]=bits<=INT32_MAX ? (int32_t)bits : -1-(int32_t)(UINT32_MAX-bits);
            dx[i]=(int32_t)(next()%536870911)-268435455;dy[i]=(int32_t)(next()%2000001)-1000000;
            if((int64_t)e[i]+(int64_t)dy[i]*height<INT32_MIN || (int64_t)e[i]+(int64_t)dy[i]*height>INT32_MAX)valid=0;
        }
        if(valid)check(e,dx,dy,width,height);
        else{before=scan;assert(scan_edges_prepare(e,dx,dy,width,height,&scan)==SCAN_RANGE && !memcmp(&scan,&before,sizeof(scan)));}
    }
    e[0]=INT32_MIN;e[1]=e[2]=0;dx[0]=1;dx[1]=dx[2]=0;dy[0]=dy[1]=dy[2]=0;check(e,dx,dy,320,224);
    e[0]=INT32_MAX;dx[0]=-1;check(e,dx,dy,320,224);
    puts("PASS scan edges: 40000 coefficient sets, pixel-by-pixel independent int64 halfspace oracle, signed floor/remainder/zero edges, extreme bounds, atomic guards");return 0;
}

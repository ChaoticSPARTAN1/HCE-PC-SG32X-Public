#include "scan_edges.h"
#include "divide.h"
#define SCAN_TAG 0x53434e31u
static void floor_division(int32_t n,int32_t d,int32_t *q,uint32_t *r)
{
    int32_t quotient=(int32_t)divide_positive(n,d),remainder=n-quotient*d;
    if(remainder<0){quotient--;remainder+=d;}
    *q=quotient;*r=(uint32_t)remainder;
}
ScanStatus scan_edges_prepare(const int32_t e[3],const int32_t dx[3],const int32_t dy[3],
                              unsigned width,unsigned height,ScanEdges *out)
{
    ScanEdges result={0};unsigned i;
    if(!e || !dx || !dy || !out || !width || width>320 || !height || height>224)return SCAN_INVALID;
#ifdef SCAN_FORCE_FAILURE
    return SCAN_RANGE;
#endif
    for(i=0;i<3;i++) {
        ScanEdge *edge=&result.edges[i];int64_t end=(int64_t)e[i]+(int64_t)dy[i]*height;
        if(dx[i]==INT32_MIN || end<INT32_MIN || end>INT32_MAX)return SCAN_RANGE;
        edge->value=e[i];edge->delta=dy[i];edge->direction=dx[i]<0 ? -1 : (dx[i]>0 ? 1 : 0);
        if(dx[i]) {
            int32_t denominator=dx[i]<0 ? -dx[i] : dx[i];edge->denominator=(uint32_t)denominator;
            floor_division(e[i],denominator,&edge->quotient,&edge->remainder);
            floor_division(dy[i],denominator,&edge->step,&edge->step_remainder);
        }
    }
    result.tag=SCAN_TAG;result.width=width;result.remaining=height;*out=result;return SCAN_OK;
}
ScanStatus scan_edges_next(ScanEdges *state,int32_t *left,int32_t *right)
{
    int32_t low=0,high;unsigned i;int empty=0;
    if(!state || !left || !right || state->tag!=SCAN_TAG)return SCAN_INVALID;
    if(!state->remaining)return SCAN_DONE;
    high=(int32_t)state->width;
    for(i=0;i<3;i++) {
        ScanEdge *edge=&state->edges[i];int64_t bound;
        if(edge->direction>0) {
            bound=-(int64_t)edge->quotient;
            if(bound>low)low=bound>state->width ? (int32_t)state->width : (int32_t)bound;
        } else if(edge->direction<0) {
            bound=(int64_t)edge->quotient+1;
            if(bound<high)high=bound<0 ? 0 : (int32_t)bound;
        } else if(edge->value<0)empty=1;
        if(edge->direction) {
            edge->quotient+=edge->step;edge->remainder+=edge->step_remainder;
            if(edge->remainder>=edge->denominator){edge->remainder-=edge->denominator;edge->quotient++;}
        } else edge->value+=edge->delta;
    }
    if(empty || low>=high)low=high=0;
    state->remaining--;*left=low;*right=high;return SCAN_OK;
}

#include "bvh.h"
#include "culling.h"
#include "scene-config.h"
static uint8_t selected[(WORLD_TRIANGLE_COUNT+7)/8];
static uint8_t node_seen[(WORLD_BVH_NODE_COUNT+7)/8];
static uint32_t word(const uint8_t *p)
{
#ifdef __sh__
    return *(const uint32_t *)p;
#else
    return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];
#endif
}
static int32_t signed_word(const uint8_t *p)
{uint32_t n=word(p);return n<=INT32_MAX ? (int32_t)n : -1-(int32_t)(UINT32_MAX-n);}
static void progress(const RasterHooks *hooks)
{if(hooks && hooks->progress)hooks->progress(hooks->context);}
static void bounds(const uint8_t *p,CullAabb *box)
{unsigned i;for(i=0;i<3;i++){box->min[i]=signed_word(p+i*4);box->max[i]=signed_word(p+12+i*4);}}
static int contains(const CullAabb *outer,const CullAabb *inner)
{unsigned i;for(i=0;i<3;i++)if(inner->min[i]<outer->min[i] || inner->max[i]>outer->max[i])return 0;return 1;}
static int source_face_inside(const WorldScene *s,unsigned face,const CullAabb *box)
{
    const uint8_t *triangle=s->data+s->triangle_offset+face*16;unsigned i,j;
    for(i=0;i<3;i++) {
        unsigned index=word(triangle+i*4);const uint8_t *v=s->data+s->vertex_offset+index*28;
        for(j=0;j<3;j++){int32_t n=signed_word(v+j*4);if(n<box->min[j] || n>box->max[j])return 0;}
    }
    return 1;
}
int world_bvh_open(const uint8_t *data,uint32_t bytes,const WorldScene *scene,WorldBvh *out,const RasterHooks *hooks)
{
    WorldBvh b;struct {uint32_t node,depth;} stack[WORLD_BVH_DEPTH+1];unsigned top=0,i,visited=0,faces=0,max_depth=0;
    if(!data || !scene || !out || bytes<64 || ((uintptr_t)data&3) || word(data)!=0x42564831 || word(data+4)!=1 || word(data+8)!=bytes)return 0;
    b.data=data;b.bytes=bytes;b.faces=word(data+12);b.nodes=word(data+16);b.index_offset=word(data+28);b.depth=word(data+32);
    if(b.faces!=scene->triangles || b.nodes!=WORLD_BVH_NODE_COUNT || b.depth!=WORLD_BVH_DEPTH || word(data+20)!=b.faces || word(data+24)!=64 ||
       b.index_offset!=64+b.nodes*32 || bytes!=b.index_offset+b.faces*4 || !word(data+36) || word(data+36)>64)return 0;
    for(i=40;i<64;i+=4)if(word(data+i))return 0;
    for(i=0;i<sizeof(selected);i++)selected[i]=0;
    for(i=0;i<sizeof(node_seen);i++)node_seen[i]=0;
    stack[top].node=0;stack[top++].depth=1;
    while(top) {
        uint32_t node,depth,a,c;const uint8_t *raw;CullAabb box;
        top--;node=stack[top].node;depth=stack[top].depth;
        if(node>=b.nodes || depth>b.depth || (node_seen[node>>3]&(1u<<(node&7))))return 0;
        node_seen[node>>3]|=(uint8_t)(1u<<(node&7));visited++;if(depth>max_depth)max_depth=depth;
        raw=data+64+node*32;bounds(raw,&box);a=word(raw+24);c=word(raw+28);
        for(i=0;i<3;i++)if(box.min[i]>box.max[i])return 0;
        if(c&0x80000000u) {
            unsigned count=c&0x7fffffffu,j;
            if(!count || count>word(data+36) || a>b.faces || count>b.faces-a)return 0;
            for(j=0;j<count;j++) {
                unsigned face=word(data+b.index_offset+(a+j)*4);
                if(face>=b.faces || (selected[face>>3]&(1u<<(face&7))) || !source_face_inside(scene,face,&box))return 0;
                selected[face>>3]|=(uint8_t)(1u<<(face&7));faces++;
            }
        } else {
            CullAabb child;
            if(a<=node || c<=node || a>=b.nodes || c>=b.nodes || top+2>WORLD_BVH_DEPTH+1)return 0;
            bounds(data+64+a*32,&child);if(!contains(&box,&child))return 0;
            bounds(data+64+c*32,&child);if(!contains(&box,&child))return 0;
            stack[top].node=c;stack[top++].depth=depth+1;stack[top].node=a;stack[top++].depth=depth+1;
        }
        progress(hooks);
    }
    if(visited!=b.nodes || faces!=b.faces || max_depth!=b.depth)return 0;
    *out=b;return 1;
}
int world_bvh_select(const WorldBvh *b,const ViewPrepared *view,WorldCullStats *stats,const RasterHooks *hooks)
{
    CullPrepared prepared;uint32_t stack[WORLD_BVH_DEPTH+1];unsigned i,top=0;
    if(!b || !view || !stats || cull_prepare(&view->camera,&view->frustum,&prepared)!=CULL_READY)return 0;
    for(i=0;i<sizeof(selected);i++)selected[i]=0;
    stack[top++]=0;
    while(top) {
        unsigned node=stack[--top];const uint8_t *raw=b->data+64+node*32;CullAabb box;uint32_t a,c;
        bounds(raw,&box);stats->tested++;
        if(cull_test_aabb(&prepared,&box)==CULL_OUTSIDE){stats->rejected++;progress(hooks);continue;}
        a=word(raw+24);c=word(raw+28);
        if(c&0x80000000u) {
            unsigned count=c&0x7fffffffu,j;
            for(j=0;j<count;j++){unsigned face=word(b->data+b->index_offset+(a+j)*4);selected[face>>3]|=(uint8_t)(1u<<(face&7));}
            stats->candidates+=count;
        } else {
            if(top+2>WORLD_BVH_DEPTH+1)return 0;
            stack[top++]=c;stack[top++]=a;
        }
        progress(hooks);
    }
    return 1;
}
int world_bvh_selected(unsigned face)
{return face<WORLD_TRIANGLE_COUNT && (selected[face>>3]&(1u<<(face&7)))!=0;}

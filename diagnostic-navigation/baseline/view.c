#include "view.h"

#define VIEW_TAG 0x56313031u
#define ROT_ONE 1073741824
static uint64_t magnitude(int64_t n) {return n<0 ? (uint64_t)(-n) : (uint64_t)n;}
static int64_t rounded_shift(int64_t n,unsigned bits)
{int64_t half=(int64_t)1<<(bits-1);return n<0 ? -(((-n)+half)/((int64_t)1<<bits)) : (n+half)/((int64_t)1<<bits);}
static uint32_t fraction_q30(uint64_t numerator,uint64_t denominator)
{
    uint32_t result=0;unsigned i;
    if(numerator>=denominator)return 1u<<30;
    for(i=0;i<30;i++){numerator*=2;result*=2;if(numerator>=denominator){numerator-=denominator;result++;}}
    return result;
}
static int valid(const ViewPrepared *view) {return view && view->tag==VIEW_TAG;}

ViewStatus view_prepare(const ViewCamera *camera,const ViewFrustum *frustum,const ViewViewport *viewport,ViewPrepared *out)
{
    unsigned row,other,i;ViewPrepared prepared;
    if(!camera || !frustum || !viewport || !out || frustum->near_z<256 || frustum->far_z<=frustum->near_z ||
       frustum->tan_x<4096 || frustum->tan_x>1048576 || frustum->tan_y<4096 || frustum->tan_y>1048576 ||
       !viewport->width || !viewport->height || viewport->x+viewport->width>320 || viewport->y+viewport->height>224)return VIEW_INVALID;
    for(row=0;row<3;row++) {
        int64_t length=0;uint64_t sum=0;
        for(i=0;i<3;i++) {
            int32_t value=camera->basis[row*3+i];
            if(value < -ROT_ONE || value>ROT_ONE)return VIEW_INVALID;
            length+=(int64_t)value*value;sum+=magnitude(value);
        }
        if(sum>2147483647u || magnitude(length-((int64_t)1<<60))>((uint64_t)1<<34))return VIEW_INVALID;
        for(other=0;other<row;other++) {
            int64_t dot=0;for(i=0;i<3;i++)dot+=(int64_t)camera->basis[row*3+i]*camera->basis[other*3+i];
            if(magnitude(dot)>((uint64_t)1<<34))return VIEW_INVALID;
        }
    }
    prepared.tag=VIEW_TAG;prepared.camera=*camera;prepared.frustum=*frustum;prepared.viewport=*viewport;
    prepared.focal_x_q16=(uint32_t)(((uint64_t)viewport->width*8u*4294967296u+(uint32_t)frustum->tan_x/2)/(uint32_t)frustum->tan_x);
    prepared.focal_y_q16=(uint32_t)(((uint64_t)viewport->height*8u*4294967296u+(uint32_t)frustum->tan_y/2)/(uint32_t)frustum->tan_y);
    *out=prepared;return VIEW_OK;
}

ViewStatus view_transform(const ViewPrepared *view,const ViewVertex *world,ViewVertex *out)
{
    ViewVertex result;int64_t delta[3],value;unsigned row,i;int32_t coordinates[3];
    if(!valid(view) || !world || !out)return VIEW_INVALID;
    delta[0]=(int64_t)world->x-view->camera.position[0];delta[1]=(int64_t)world->y-view->camera.position[1];delta[2]=(int64_t)world->z-view->camera.position[2];
    for(row=0;row<3;row++) {
        value=0;for(i=0;i<3;i++)value+=delta[i]*view->camera.basis[row*3+i];
        value=rounded_shift(value,30);if(value<INT32_MIN || value>INT32_MAX)return VIEW_RANGE;
        coordinates[row]=(int32_t)value;
    }
    result.x=coordinates[0];result.y=coordinates[1];result.z=coordinates[2];
    for(i=0;i<4;i++)result.attributes[i]=world->attributes[i];
    *out=result;return VIEW_OK;
}

static int64_t distance(const ViewPrepared *view,const ViewVertex *v,unsigned plane,int32_t depth)
{
    switch(plane) {
    case 0:return ((int64_t)v->z-view->frustum.near_z)*65536;
    case 1:return ((int64_t)view->frustum.far_z-v->z)*65536;
    case 2:return (int64_t)v->z*view->frustum.tan_x+(int64_t)v->x*65536;
    case 3:return (int64_t)v->z*view->frustum.tan_x-(int64_t)v->x*65536;
    case 4:return (int64_t)v->z*view->frustum.tan_y+(int64_t)v->y*65536;
    case 5:return (int64_t)v->z*view->frustum.tan_y-(int64_t)v->y*65536;
    case 6:return ((int64_t)depth-v->z)*65536;
    default:return ((int64_t)v->z-depth)*65536;
    }
}
static int same(const ViewVertex *a,const ViewVertex *b)
{unsigned i;if(a->x!=b->x || a->y!=b->y || a->z!=b->z)return 0;for(i=0;i<4;i++)if(a->attributes[i]!=b->attributes[i])return 0;return 1;}
static int greater(const ViewVertex *a,const ViewVertex *b)
{
    unsigned i;if(a->x!=b->x)return a->x>b->x;if(a->y!=b->y)return a->y>b->y;if(a->z!=b->z)return a->z>b->z;
    for(i=0;i<4;i++)if(a->attributes[i]!=b->attributes[i])return a->attributes[i]>b->attributes[i];
    return 0;
}
static int32_t interpolate(int32_t a,int32_t b,uint32_t t)
{return (int32_t)((int64_t)a+rounded_shift(((int64_t)b-a)*t,30));}
static ViewStatus intersection(const ViewPrepared *view,const ViewVertex *from,const ViewVertex *to,unsigned plane,int32_t depth,ViewVertex *out)
{
    const ViewVertex *a=from,*b=to,*swap;int64_t da,db,limit;uint32_t t;unsigned i;
    if(greater(a,b)){swap=a;a=b;b=swap;}
    da=distance(view,a,plane,depth);db=distance(view,b,plane,depth);
    t=fraction_q30(magnitude(da),magnitude(da)+magnitude(db));
    out->x=interpolate(a->x,b->x,t);out->y=interpolate(a->y,b->y,t);out->z=interpolate(a->z,b->z,t);
    for(i=0;i<4;i++)out->attributes[i]=interpolate(a->attributes[i],b->attributes[i],t);
    if(plane==0)out->z=view->frustum.near_z;
    else if(plane==1)out->z=view->frustum.far_z;
    else if(plane>=6)out->z=depth;
    else {
        limit=(int64_t)out->z*(plane<4 ? view->frustum.tan_x : view->frustum.tan_y)/65536;
        if(limit<0 || limit>INT32_MAX)return VIEW_RANGE;
        if(plane==2)out->x=-(int32_t)limit;else if(plane==3)out->x=(int32_t)limit;
        else if(plane==4)out->y=-(int32_t)limit;else out->y=(int32_t)limit;
    }
    return VIEW_OK;
}
static ViewStatus append(ViewPolygon *polygon,const ViewVertex *vertex)
{
    if(polygon->count && same(&polygon->vertices[polygon->count-1],vertex))return VIEW_OK;
    if(polygon->count==VIEW_POLYGON_CAPACITY)return VIEW_CAPACITY;
    polygon->vertices[polygon->count++]=*vertex;return VIEW_OK;
}
static ViewStatus clip_plane(const ViewPrepared *view,const ViewPolygon *input,unsigned plane,int32_t depth,ViewPolygon *output)
{
    unsigned i;ViewStatus status;output->count=0;
    for(i=0;i<input->count;i++) {
        const ViewVertex *a=&input->vertices[i],*b=&input->vertices[(i+1)%input->count];
        int inside_a=distance(view,a,plane,depth)>=0,inside_b=distance(view,b,plane,depth)>=0;
        if(inside_a!=inside_b) {
            ViewVertex vertex;status=intersection(view,a,b,plane,depth,&vertex);if(status!=VIEW_OK)return status;
            status=append(output,&vertex);if(status!=VIEW_OK)return status;
        }
        if(inside_b){status=append(output,b);if(status!=VIEW_OK)return status;}
    }
    if(output->count>1 && same(&output->vertices[0],&output->vertices[output->count-1]))output->count--;
    return VIEW_OK;
}
static void commit_polygon(ViewPolygon *out,const ViewPolygon *input)
{unsigned i;for(i=0;i<input->count;i++)out->vertices[i]=input->vertices[i];out->count=input->count;}
typedef struct {int64_t values[7];} ClipVertex;
typedef struct {ClipVertex vertices[VIEW_POLYGON_CAPACITY];uint32_t count;} ClipPolygon;
static uint64_t fraction_q32(uint64_t numerator,uint64_t denominator)
{
    uint64_t result=0;unsigned i;
    if(numerator>=denominator)return (uint64_t)1<<32;
    for(i=0;i<32;i++){numerator*=2;result*=2;if(numerator>=denominator){numerator-=denominator;result++;}}
    return result;
}
static int64_t clip_lerp(int64_t a,int64_t b,uint64_t t)
{
    uint64_t delta=magnitude(b-a),whole=delta>>32,part=delta&0xffffffffu;
    uint64_t amount=whole*t+((part*t+((uint64_t)1<<31))>>32);
    return b<a ? a-(int64_t)amount : a+(int64_t)amount;
}
static int64_t clip_distance(const ViewPrepared *view,const ClipVertex *v,unsigned plane)
{
    int64_t x=v->values[0],y=v->values[1],z=v->values[2];
    switch(plane){case 0:return (z-(int64_t)view->frustum.near_z*256)*65536;
    case 1:return ((int64_t)view->frustum.far_z*256-z)*65536;
    case 2:return z*view->frustum.tan_x+x*65536;case 3:return z*view->frustum.tan_x-x*65536;
    case 4:return z*view->frustum.tan_y+y*65536;default:return z*view->frustum.tan_y-y*65536;}
}
static int clip_compare(const ClipVertex *a,const ClipVertex *b)
{unsigned i;for(i=0;i<7;i++)if(a->values[i]!=b->values[i])return a->values[i]>b->values[i] ? 1 : -1;return 0;}
static ViewStatus clip_append(ClipPolygon *out,const ClipVertex *vertex)
{
    if(out->count && !clip_compare(&out->vertices[out->count-1],vertex))return VIEW_OK;
    if(out->count==VIEW_POLYGON_CAPACITY)return VIEW_CAPACITY;
    out->vertices[out->count++]=*vertex;return VIEW_OK;
}
static ViewStatus precise_plane(const ViewPrepared *view,const ClipPolygon *input,unsigned plane,ClipPolygon *output)
{
    unsigned i,j;ViewStatus status;output->count=0;
    for(i=0;i<input->count;i++) {
        const ClipVertex *a=&input->vertices[i],*b=&input->vertices[(i+1)%input->count];
        int64_t da=clip_distance(view,a,plane),db=clip_distance(view,b,plane);
        if((da>=0)!=(db>=0)) {
            ClipVertex vertex;const ClipVertex *first=a,*last=b,*swap;uint64_t t;
            if(clip_compare(first,last)>0){swap=first;first=last;last=swap;}
            da=clip_distance(view,first,plane);db=clip_distance(view,last,plane);
            t=fraction_q32(magnitude(da),magnitude(da)+magnitude(db));
            for(j=0;j<7;j++)vertex.values[j]=clip_lerp(first->values[j],last->values[j],t);
            if(plane==0)vertex.values[2]=(int64_t)view->frustum.near_z*256;
            else if(plane==1)vertex.values[2]=(int64_t)view->frustum.far_z*256;
            else {
                int64_t limit=vertex.values[2]*(plane<4 ? view->frustum.tan_x : view->frustum.tan_y)/65536;
                vertex.values[plane<4 ? 0 : 1]=(plane==2 || plane==4) ? -limit : limit;
            }
            status=clip_append(output,&vertex);if(status!=VIEW_OK)return status;
        }
        if(clip_distance(view,b,plane)>=0){status=clip_append(output,b);if(status!=VIEW_OK)return status;}
    }
    if(output->count>1 && !clip_compare(&output->vertices[0],&output->vertices[output->count-1]))output->count--;
    return VIEW_OK;
}
ViewStatus view_clip_triangle(const ViewPrepared *view,const ViewVertex vertices[3],ViewPolygon *out)
{
    ClipPolygon a,b;ViewPolygon result;unsigned i,j,plane,any=0,common=63;ViewStatus status;
    if(!valid(view) || !vertices || !out)return VIEW_INVALID;
    for(i=0;i<3;i++) {
        unsigned code=0;for(plane=0;plane<6;plane++)if(distance(view,&vertices[i],plane,0)<0)code|=1u<<plane;
        any|=code;common&=code;
    }
    if(common){out->count=0;return VIEW_EMPTY;}
    if(!any){for(i=0;i<3;i++)out->vertices[i]=vertices[i];out->count=3;return VIEW_OK;}
    a.count=3;
    for(i=0;i<3;i++) {
        a.vertices[i].values[0]=(int64_t)vertices[i].x*256;a.vertices[i].values[1]=(int64_t)vertices[i].y*256;a.vertices[i].values[2]=(int64_t)vertices[i].z*256;
        for(j=0;j<4;j++)a.vertices[i].values[3+j]=(int64_t)vertices[i].attributes[j]*256;
    }
    for(plane=0;plane<6;plane++) {
        status=precise_plane(view,&a,plane,&b);if(status!=VIEW_OK)return status;
        a.count=b.count;for(i=0;i<b.count;i++)a.vertices[i]=b.vertices[i];
        if(a.count<3){out->count=0;return VIEW_EMPTY;}
    }
    result.count=0;
    for(i=0;i<a.count;i++) {
        ViewVertex v;int32_t values[7];int64_t x,y;
        for(j=0;j<7;j++){int64_t value=rounded_shift(a.vertices[i].values[j],8);if(value<INT32_MIN || value>INT32_MAX)return VIEW_RANGE;values[j]=(int32_t)value;}
        v.x=values[0];v.y=values[1];v.z=values[2];for(j=0;j<4;j++)v.attributes[j]=values[j+3];
        x=(int64_t)v.z*view->frustum.tan_x/65536;y=(int64_t)v.z*view->frustum.tan_y/65536;
        if(v.x < -x)v.x=(int32_t)-x;else if(v.x>x)v.x=(int32_t)x;
        if(v.y < -y)v.y=(int32_t)-y;else if(v.y>y)v.y=(int32_t)y;
        status=append(&result,&v);if(status!=VIEW_OK)return status;
    }
    if(result.count>1 && same(&result.vertices[0],&result.vertices[result.count-1]))result.count--;
    if(result.count<3){out->count=0;return VIEW_EMPTY;}
    commit_polygon(out,&result);return VIEW_OK;
}

ViewStatus view_project_vertex(const ViewPrepared *view,const ViewVertex *vertex,int32_t nearest_z,ViewProjectedVertex *out)
{
    ViewProjectedVertex result;int64_t rx,ry,sx,sy;uint64_t numerator,denominator,q;uint32_t fraction;unsigned i;
    if(!valid(view) || !vertex || !out)return VIEW_INVALID;
    for(i=0;i<6;i++)if(distance(view,vertex,i,0)<0)return VIEW_RANGE;
    if(nearest_z<view->frustum.near_z || nearest_z>vertex->z)return VIEW_RANGE;
    q=(uint64_t)(uint32_t)nearest_z*1048576u/(uint32_t)vertex->z;if(q<1024)return VIEW_RANGE;
    rx=(int64_t)vertex->x*1048576/vertex->z;ry=(int64_t)vertex->y*1048576/vertex->z;
    sx=view->viewport.x*16+view->viewport.width*8+rounded_shift(rx*view->focal_x_q16,36);
    sy=view->viewport.y*16+view->viewport.height*8-rounded_shift(ry*view->focal_y_q16,36);
    if(sx<view->viewport.x*16 || sx>(view->viewport.x+view->viewport.width)*16 ||
       sy<view->viewport.y*16 || sy>(view->viewport.y+view->viewport.height)*16)return VIEW_RANGE;
    result.raster.x=(int32_t)sx;result.raster.y=(int32_t)sy;result.raster.u=vertex->attributes[0];result.raster.v=vertex->attributes[1];result.raster.q=(int32_t)q;
    numerator=(uint64_t)(uint32_t)view->frustum.far_z*(uint32_t)(vertex->z-view->frustum.near_z);
    denominator=(uint64_t)(uint32_t)vertex->z*(uint32_t)(view->frustum.far_z-view->frustum.near_z);
    fraction=fraction_q30(numerator,denominator);
    result.raster.depth=(uint16_t)(((uint64_t)fraction*65534u+(1u<<29))>>30);
    for(i=0;i<4;i++)result.attributes[i]=vertex->attributes[i];
    *out=result;return VIEW_OK;
}

ViewStatus view_project_triangle(const ViewPrepared *view,const ViewVertex vertices[3],ViewProjectedTriangle *out,uint32_t capacity,uint32_t *count)
{
    ViewPolygon remaining,front,back;ViewProjectedTriangle triangles[VIEW_TRIANGLE_CAPACITY];
    uint32_t used=0;unsigned band,i,j;ViewStatus status;
    if(!out || !count)return VIEW_INVALID;
    status=view_clip_triangle(view,vertices,&remaining);if(status==VIEW_EMPTY){*count=0;return status;}if(status!=VIEW_OK)return status;
    for(band=0;band<3;band++) {
        int32_t min=remaining.vertices[0].z,max=min;int64_t boundary;int split;
        for(i=1;i<remaining.count;i++){if(remaining.vertices[i].z<min)min=remaining.vertices[i].z;if(remaining.vertices[i].z>max)max=remaining.vertices[i].z;}
        boundary=(int64_t)min*512;split=max>boundary;
        if(band==2 && split)return VIEW_RANGE;
        if(split) {
            status=clip_plane(view,&remaining,6,(int32_t)boundary,&front);if(status!=VIEW_OK)return status;
            status=clip_plane(view,&remaining,7,(int32_t)boundary,&back);if(status!=VIEW_OK)return status;
        } else commit_polygon(&front,&remaining);
        for(i=1;i+1<front.count;i++) {
            ViewVertex *corners[3]={&front.vertices[0],&front.vertices[i],&front.vertices[i+1]};
            if(used==VIEW_TRIANGLE_CAPACITY)return VIEW_CAPACITY;
            for(j=0;j<3;j++){status=view_project_vertex(view,corners[j],min,&triangles[used].vertices[j]);if(status!=VIEW_OK)return status;}
            used++;
        }
        if(!split)break;
        commit_polygon(&remaining,&back);
    }
    if(used>capacity)return VIEW_CAPACITY;
    for(i=0;i<used;i++)out[i]=triangles[i];
    *count=used;return used ? VIEW_OK : VIEW_EMPTY;
}

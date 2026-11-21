#include "view.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define Q 65536
#define R 1073741824
static uint32_t random_state=0x2a7f3915;
static uint32_t random_value(void){random_state=random_state*1664525u+1013904223u;return random_state;}
static ViewVertex vertex(double x,double y,double z)
{
    ViewVertex v;v.x=(int32_t)llround(x*Q);v.y=(int32_t)llround(y*Q);v.z=(int32_t)llround(z*Q);
    v.attributes[0]=2*v.x+3*v.y-v.z;v.attributes[1]=987654;v.attributes[2]=v.x+v.y+v.z;v.attributes[3]=-1234567;return v;
}
static ViewCamera identity(void)
{ViewCamera c={{0,0,0},{R,0,0,0,R,0,0,0,R}};return c;}
static ViewPrepared prepared(void)
{
    ViewCamera c=identity();ViewFrustum f={Q,100*Q,Q,Q};ViewViewport p={0,0,160,112};ViewPrepared v;
    assert(view_prepare(&c,&f,&p,&v)==VIEW_OK);return v;
}
typedef struct {double values[7];} RefVertex;
typedef struct {RefVertex v[16];unsigned count;} RefPolygon;
static double distance(const ViewPrepared *p,const RefVertex *v,unsigned plane)
{
    double x=v->values[0],y=v->values[1],z=v->values[2];
    switch(plane){case 0:return z-p->frustum.near_z;case 1:return p->frustum.far_z-z;
    case 2:return z*p->frustum.tan_x/Q+x;case 3:return z*p->frustum.tan_x/Q-x;
    case 4:return z*p->frustum.tan_y/Q+y;default:return z*p->frustum.tan_y/Q-y;}
}
static RefPolygon reference_clip(const ViewPrepared *p,const ViewVertex input[3])
{
    RefPolygon a,b;unsigned i,j,plane;a.count=3;
    for(i=0;i<3;i++){a.v[i].values[0]=input[i].x;a.v[i].values[1]=input[i].y;a.v[i].values[2]=input[i].z;for(j=0;j<4;j++)a.v[i].values[3+j]=input[i].attributes[j];}
    for(plane=0;plane<6;plane++) {
        b.count=0;
        for(i=0;i<a.count;i++) {
            RefVertex *x=&a.v[i],*y=&a.v[(i+1)%a.count];double dx=distance(p,x,plane),dy=distance(p,y,plane);
            if((dx>=0)!=(dy>=0)){double t=dx/(dx-dy);for(j=0;j<7;j++)b.v[b.count].values[j]=x->values[j]+t*(y->values[j]-x->values[j]);b.count++;}
            if(dy>=0)b.v[b.count++]=*y;
        }
        a=b;
    }
    return a;
}
static uint8_t image[160*112+2];static uint16_t depth[160*112+2];
static uint32_t framebuffer_hash(void)
{uint32_t h=2166136261u;unsigned i;for(i=0;i<sizeof(image);i++)h=(h^image[i])*16777619u;for(i=0;i<sizeof(depth)/sizeof(depth[0]);i++)h=(h^depth[i])*16777619u;return h;}
int main(void)
{
    ViewPrepared p=prepared(),unchanged;ViewCamera camera=identity();ViewFrustum f=p.frustum;ViewViewport vp=p.viewport;
    ViewVertex point=vertex(1,-2,4),result;ViewProjectedVertex projected;ViewPolygon polygon;
    ViewProjectedTriangle triangles[VIEW_TRIANGLE_CAPACITY],before[VIEW_TRIANGLE_CAPACITY];uint32_t count;unsigned i,j,n,range_guards=0;
    assert(view_transform(&p,&point,&result)==VIEW_OK && result.x==point.x && result.y==point.y && result.z==point.z);
    camera.position[0]=Q;camera.position[1]=2*Q;camera.position[2]=3*Q;
    assert(view_prepare(&camera,&f,&vp,&p)==VIEW_OK && view_transform(&p,&point,&result)==VIEW_OK);
    assert(result.x==0 && result.y==-4*Q && result.z==Q && result.attributes[1]==987654);
    camera=identity();camera.basis[0]=0;camera.basis[1]=-R;camera.basis[4]=0;camera.basis[5]=R;camera.basis[6]=R;camera.basis[8]=0;
    point=vertex(4,2,1);assert(view_prepare(&camera,&f,&vp,&p)==VIEW_OK && view_transform(&p,&point,&result)==VIEW_OK);
    assert(result.x==-2*Q && result.y==Q && result.z==4*Q);
    p=prepared();unchanged=p;camera=identity();camera.basis[0]=0;
    assert(view_prepare(&camera,&f,&vp,&p)==VIEW_INVALID && memcmp(&p,&unchanged,sizeof(p))==0);
    camera=identity();camera.position[0]=INT32_MAX;assert(view_prepare(&camera,&f,&vp,&p)==VIEW_OK);
    point=vertex(0,0,2);point.x=INT32_MIN;result=point;assert(view_transform(&p,&point,&result)==VIEW_RANGE && result.x==INT32_MIN);
    p=prepared();point=vertex(0,0,1);assert(view_project_vertex(&p,&point,Q,&projected)==VIEW_OK);
    assert(projected.raster.x==1280 && projected.raster.y==896 && projected.raster.depth==0 && projected.raster.q==1048576);
    point=vertex(100,100,100);assert(view_project_vertex(&p,&point,Q,&projected)==VIEW_OK && projected.raster.x==2560 && projected.raster.y==0 && projected.raster.depth==65534);
    {
        ViewVertex input[3]={vertex(-0.5,-0.5,0.5),vertex(0.5,-0.5,2),vertex(0,0.5,2)};
        assert(view_clip_triangle(&p,input,&polygon)==VIEW_OK && polygon.count==4);
        for(i=0;i<polygon.count;i++)assert(polygon.vertices[i].z>=Q);
        memset(triangles,0xa5,sizeof(triangles));memcpy(before,triangles,sizeof(before));count=0xabcdef01;
        assert(view_project_triangle(&p,input,triangles,0,&count)==VIEW_CAPACITY && count==0xabcdef01 && memcmp(before,triangles,sizeof(before))==0);
        assert(view_project_triangle(&p,input,triangles,VIEW_TRIANGLE_CAPACITY,&count)==VIEW_OK && count==2);
    }
    {
        ViewVertex input[3]={vertex(0,0,0.5),vertex(0.5,0,0.5),vertex(0,0.5,0.5)};
        assert(view_clip_triangle(&p,input,&polygon)==VIEW_EMPTY && polygon.count==0);
    }
    for(n=0;n<1000;n++) {
        double yaw=(random_value()%628318)/100000.0,c=cos(yaw),s=sin(yaw);ViewVertex input;
        camera=identity();camera.basis[0]=(int32_t)llround(c*R);camera.basis[1]=(int32_t)llround(s*R);camera.basis[3]=(int32_t)llround(-s*R);camera.basis[4]=(int32_t)llround(c*R);
        assert(view_prepare(&camera,&f,&vp,&p)==VIEW_OK);input=vertex((int)(random_value()%2001)-1000,(int)(random_value()%2001)-1000,4);
        assert(view_transform(&p,&input,&result)==VIEW_OK);
        assert(fabs(result.x-(c*input.x+s*input.y))<=2 && fabs(result.y-(-s*input.x+c*input.y))<=2);
    }
    for(n=0;n<2500;n++) {
        int64_t limit;double expected_x,expected_y,expected_depth;
        camera=identity();f.near_z=256+(int32_t)(random_value()%100000);f.far_z=INT32_MAX;
        f.tan_x=4096+(int32_t)(random_value()%1044481);f.tan_y=4096+(int32_t)(random_value()%1044481);
        vp.width=(uint16_t)(16+random_value()%305);vp.height=(uint16_t)(16+random_value()%209);
        vp.x=(uint16_t)(random_value()%(321-vp.width));vp.y=(uint16_t)(random_value()%(225-vp.height));
        assert(view_prepare(&camera,&f,&vp,&p)==VIEW_OK);
        point.z=f.near_z+(int32_t)(random_value()%((uint32_t)f.far_z-f.near_z+1));
        limit=(int64_t)point.z*f.tan_x/Q;if(limit>INT32_MAX)limit=INT32_MAX;
        point.x=(int32_t)(limit*((int)(random_value()&65535)-32768)/32768);
        limit=(int64_t)point.z*f.tan_y/Q;if(limit>INT32_MAX)limit=INT32_MAX;
        point.y=(int32_t)(limit*((int)(random_value()&65535)-32768)/32768);
        assert(view_project_vertex(&p,&point,point.z,&projected)==VIEW_OK);
        expected_x=vp.x*16+vp.width*8+(double)point.x/point.z*vp.width*8*Q/f.tan_x;
        expected_y=vp.y*16+vp.height*8-(double)point.y/point.z*vp.height*8*Q/f.tan_y;
        expected_depth=(double)f.far_z*(point.z-f.near_z)/((double)point.z*(f.far_z-f.near_z))*65534;
        assert(fabs(projected.raster.x-expected_x)<=1 && fabs(projected.raster.y-expected_y)<=1 && fabs(projected.raster.depth-expected_depth)<=1);
    }
    p=prepared();p.frustum.far_z=8*Q;
    /* Reprepare after changing parameters: prepared records are immutable. */
    f=p.frustum;vp=p.viewport;camera=identity();assert(view_prepare(&camera,&f,&vp,&p)==VIEW_OK);
    for(n=0;n<1600;n++) {
        ViewVertex input[3];RefPolygon reference;ViewStatus status;RasterSurface target={image+1,depth+1,160,112,160,0,0,160,112,17920};
        for(i=0;i<3;i++)input[i]=vertex(((int)(random_value()%20001)-10000)/1000.0,((int)(random_value()%20001)-10000)/1000.0,((int)(random_value()%12001)-2000)/1000.0);
        reference=reference_clip(&p,input);status=view_clip_triangle(&p,input,&polygon);
        if(reference.count<3){assert(status==VIEW_EMPTY);continue;}
        assert(status==VIEW_OK && polygon.count==reference.count);
        for(i=0;i<polygon.count;i++) {
            double nearest=1e100;
            for(j=0;j<reference.count;j++) {
                double d=fabs(polygon.vertices[i].x-reference.v[j].values[0])+fabs(polygon.vertices[i].y-reference.v[j].values[1])+fabs(polygon.vertices[i].z-reference.v[j].values[2]);
                if(d<nearest)nearest=d;
            }
            assert(nearest<16);
        }
        memset(image,0xa5,sizeof(image));memset(depth,0xa5,sizeof(depth));assert(raster_clear(&target,0,0)==RASTER_OK);
        assert(view_project_triangle(&p,input,triangles,VIEW_TRIANGLE_CAPACITY,&count)==VIEW_OK);
        for(i=0;i<count;i++) {
            RasterVertex raster[3];
            for(j=0;j<3;j++){raster[j]=triangles[i].vertices[j].raster;raster[j].u=raster[j].v=0;assert(raster[j].x>=0 && raster[j].x<=2560 && raster[j].y>=0 && raster[j].y<=1792);}
            {
                uint32_t before_hash=framebuffer_hash();RasterStatus r=raster_triangle(&target,raster,RASTER_FLAT,1,0,0,0);
                assert(r==RASTER_OK || r==RASTER_DEGENERATE || r==RASTER_RANGE);
                if(r==RASTER_RANGE){range_guards++;assert(framebuffer_hash()==before_hash);}
            }
        }
        assert(image[0]==0xa5 && image[17921]==0xa5 && depth[0]==0xa5a5 && depth[17921]==0xa5a5);
    }
    {
        ViewVertex edge[3]={{-2*Q,0,Q,{INT32_MIN,INT32_MAX,0,1}},{2*Q,0,Q,{INT32_MAX,INT32_MIN,1,0}},{0,Q,2*Q,{0,0,INT32_MAX,INT32_MIN}}};
        ViewVertex reverse[3]={edge[1],edge[0],edge[2]};ViewPolygon a,b;
        p=prepared();assert(view_clip_triangle(&p,edge,&a)==VIEW_OK && view_clip_triangle(&p,reverse,&b)==VIEW_OK && a.count==b.count);
        for(i=0;i<a.count;i++) {
            int found=0;
            for(j=0;j<b.count;j++)if(!memcmp(&a.vertices[i],&b.vertices[j],sizeof(ViewVertex)))found=1;
            assert(found);
        }
    }
    {
        ViewVertex input[3]={{0,0,256,{0,0,0,0}},{100*Q,0,INT32_MAX,{0,0,0,0}},{0,100*Q,INT32_MAX,{0,0,0,0}}};
        f.near_z=256;f.far_z=INT32_MAX;assert(view_prepare(&camera,&f,&vp,&p)==VIEW_OK);
        assert(view_project_triangle(&p,input,triangles,VIEW_TRIANGLE_CAPACITY,&count)==VIEW_OK && count>=3 && count<=VIEW_TRIANGLE_CAPACITY);
        for(i=0;i<count;i++)for(j=0;j<3;j++)assert(triangles[i].vertices[j].raster.q>=1024);
    }
    assert(range_guards==0);
    printf("PASS view: rigid transforms, overflow/atomic guards, near/far/frustum clip, 1600 double-reference triangles, framebuffer canaries, complete depth bands; %u thin-triangle raster range guards preserved pixels\n",range_guards);return 0;
}

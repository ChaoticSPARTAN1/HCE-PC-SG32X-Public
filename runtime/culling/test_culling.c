#include <assert.h>
#include <limits.h>
#include "culling.h"
static ViewCamera identity(void)
{
 ViewCamera camera={{0,0,0},{1073741824,0,0,0,1073741824,0,0,0,1073741824}};
 return camera;
}
int main(void)
{
 ViewCamera camera=identity();ViewFrustum frustum={65536,655360,65536,65536};
 CullPrepared prepared;CullAabb box={{-65536,-65536,65536},{65536,65536,131072}};
 assert(cull_prepare(&camera,&frustum,&prepared)==CULL_READY);
 assert(cull_test_aabb(&prepared,&box)==CULL_MAYBE);
 box.max[2]=65535;box.min[2]=0;assert(cull_test_aabb(&prepared,&box)==CULL_OUTSIDE);
 box.max[2]=65536;assert(cull_test_aabb(&prepared,&box)==CULL_MAYBE);
 box.min[2]=655361;box.max[2]=655362;assert(cull_test_aabb(&prepared,&box)==CULL_OUTSIDE);
 box.min[2]=655360;assert(cull_test_aabb(&prepared,&box)==CULL_MAYBE);
 box.min[2]=65536;box.max[2]=65536;
 box.min[0]=65537;box.max[0]=131072;assert(cull_test_aabb(&prepared,&box)==CULL_OUTSIDE);
 box.min[0]=65536;assert(cull_test_aabb(&prepared,&box)==CULL_MAYBE);
 box.min[0]=-131072;box.max[0]=-65537;assert(cull_test_aabb(&prepared,&box)==CULL_OUTSIDE);
 box.max[0]=-65536;assert(cull_test_aabb(&prepared,&box)==CULL_MAYBE);
 box.min[0]=0;box.max[0]=0;
 box.min[1]=65537;box.max[1]=131072;assert(cull_test_aabb(&prepared,&box)==CULL_OUTSIDE);
 box.min[1]=65536;assert(cull_test_aabb(&prepared,&box)==CULL_MAYBE);
 box.min[1]=-131072;box.max[1]=-65537;assert(cull_test_aabb(&prepared,&box)==CULL_OUTSIDE);
 box.max[1]=-65536;assert(cull_test_aabb(&prepared,&box)==CULL_MAYBE);
 box.min[0]=1;box.max[0]=0;assert(cull_test_aabb(&prepared,&box)==CULL_MAYBE);
 assert(cull_test_aabb(0,&box)==CULL_MAYBE && cull_test_aabb(&prepared,0)==CULL_MAYBE);
 assert(cull_prepare(0,&frustum,&prepared)==CULL_INVALID && prepared.tag==0);
 assert(cull_test_aabb(&prepared,&box)==CULL_MAYBE);
 assert(cull_prepare(&camera,0,&prepared)==CULL_INVALID);
 assert(cull_prepare(&camera,&frustum,0)==CULL_INVALID);
 camera.basis[0]=INT32_MIN;
 assert(cull_prepare(&camera,&frustum,&prepared)==CULL_INVALID);
 camera=identity();camera.basis[3]=1073741824;
 assert(cull_prepare(&camera,&frustum,&prepared)==CULL_INVALID);
 camera=identity();frustum.tan_x=1048577;
 assert(cull_prepare(&camera,&frustum,&prepared)==CULL_INVALID);
 frustum.tan_x=4095;assert(cull_prepare(&camera,&frustum,&prepared)==CULL_INVALID);
 frustum.tan_x=4096;frustum.near_z=255;
 assert(cull_prepare(&camera,&frustum,&prepared)==CULL_INVALID);
 frustum.near_z=256;frustum.far_z=256;
 assert(cull_prepare(&camera,&frustum,&prepared)==CULL_INVALID);
 camera=identity();camera.position[0]=INT32_MIN;camera.position[1]=INT32_MAX;
 frustum.near_z=256;frustum.far_z=INT32_MAX;frustum.tan_x=1048576;frustum.tan_y=1048576;
 assert(cull_prepare(&camera,&frustum,&prepared)==CULL_READY);
 box=(CullAabb){{INT32_MIN,INT32_MIN,INT32_MIN},{INT32_MAX,INT32_MAX,INT32_MAX}};
 assert(cull_test_aabb(&prepared,&box)==CULL_MAYBE);
 camera.basis[0]=0;camera.basis[2]=1073741824;camera.basis[6]=-1073741824;camera.basis[8]=0;
 assert(cull_prepare(&camera,&frustum,&prepared)==CULL_READY);
 assert(cull_test_aabb(&prepared,&box)==CULL_MAYBE);
 return 0;
}

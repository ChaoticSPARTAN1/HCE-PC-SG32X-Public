#include "scene.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static uint8_t color[160*112+2];static uint16_t depth[160*112+2];
int main(int argc,char **argv)
{
    FILE *f;long bytes;uint8_t *data,*texture_data=0;WorldScene scene,before;WorldTextures textures;unsigned views,camera,width,i,mode;
    if(argc!=3 && argc!=4)return 1;
    f=fopen(argv[1],"rb");if(!f)return 2;fseek(f,0,SEEK_END);bytes=ftell(f);rewind(f);data=malloc((size_t)bytes);if(!data || fread(data,1,(size_t)bytes,f)!=(size_t)bytes)return 3;fclose(f);
    if(!world_open(data,(uint32_t)bytes,&scene))return 4;
    before=scene;data[0]^=1;if(world_open(data,(uint32_t)bytes,&scene) || memcmp(&scene,&before,sizeof(scene)))return 8;data[0]^=1;
    data[scene.triangle_offset]^=128;if(world_open(data,(uint32_t)bytes,&scene) || memcmp(&scene,&before,sizeof(scene)))return 9;data[scene.triangle_offset]^=128;
    if(argc==4) {
        f=fopen(argv[3],"rb");if(!f)return 11;fseek(f,0,SEEK_END);bytes=ftell(f);rewind(f);texture_data=malloc((size_t)bytes);
        if(!texture_data || fread(texture_data,1,(size_t)bytes,f)!=(size_t)bytes)return 12;
        fclose(f);
        if(!world_textures_open(texture_data,(uint32_t)bytes,scene.triangles,&textures,0))return 13;
    }
    for(mode=0;mode<(texture_data?3u:1u);mode++)for(width=80;width<=160;width+=80)for(views=1;views<=2;views++)for(camera=0;camera<2;camera++) {
        WorldStats stats={0};char name[1024];unsigned result;
        unsigned height=(width==160?112:56)/views;
        memset(color,0xa5,sizeof(color));memset(depth,0xa5,sizeof(depth));
        if(world_render(&scene,camera,0,height,color+1,depth+1,&stats,0,0,texture_data?&textures:0,mode)!=1)return 10;
        result=(unsigned)world_render(&scene,camera,width,height,color+1,depth+1,&stats,0,0,texture_data?&textures:0,mode);
        if(result){fprintf(stderr,"render failure %u views %u camera %u\n",result,views,camera);return 5;}
        if(color[0]!=0xa5 || depth[0]!=0xa5a5)return 6;
        for(i=width*height+1;i<160*112+2;i++)if(color[i]!=0xa5 || depth[i]!=0xa5a5)return 6;
        snprintf(name,sizeof(name),"%s/reference-m%u-w%u-v%u-c%u.bin",argv[2],mode,width,views,camera);f=fopen(name,"wb");if(!f)return 7;fwrite(color+1,1,width*height,f);fclose(f);
        printf("mode=%u width=%u views=%u camera=%u surfaces=%u empty=%u projected=%u degenerate=%u unique=%u written=%u textured=%u fallback=%u\n",mode,width,views,camera,stats.source_triangles,stats.empty,stats.projected,stats.degenerate,stats.unique,stats.raster.written,stats.textured,stats.fallback);
    }
    free(texture_data);free(data);return 0;
}

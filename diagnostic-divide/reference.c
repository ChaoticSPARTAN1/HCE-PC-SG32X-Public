#include "scene.h"
#include "bvh.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static uint8_t color[160*112+2];static uint16_t depth[160*112+2];
static uint8_t saved_color[80*56];static uint16_t saved_depth[80*56];
static void put_word(uint8_t *p,uint32_t n)
{p[0]=(uint8_t)(n>>24);p[1]=(uint8_t)(n>>16);p[2]=(uint8_t)(n>>8);p[3]=(uint8_t)n;}
int main(int argc,char **argv)
{
    FILE *f;long bytes;uint8_t *data,*texture_data=0,*bvh_data=0;WorldScene scene,before;WorldTextures textures;WorldBvh bvh;unsigned views,camera,width,i,mode;
    if(argc<3 || argc>6)return 1;
    f=fopen(argv[1],"rb");if(!f)return 2;fseek(f,0,SEEK_END);bytes=ftell(f);rewind(f);data=malloc((size_t)bytes);if(!data || fread(data,1,(size_t)bytes,f)!=(size_t)bytes)return 3;fclose(f);
    if(!world_open(data,(uint32_t)bytes,&scene))return 4;
    before=scene;data[0]^=1;if(world_open(data,(uint32_t)bytes,&scene) || memcmp(&scene,&before,sizeof(scene)))return 8;data[0]^=1;
    data[scene.triangle_offset]^=128;if(world_open(data,(uint32_t)bytes,&scene) || memcmp(&scene,&before,sizeof(scene)))return 9;data[scene.triangle_offset]^=128;
    if(argc>=4) {
        f=fopen(argv[3],"rb");if(!f)return 11;fseek(f,0,SEEK_END);bytes=ftell(f);rewind(f);texture_data=malloc((size_t)bytes);
        if(!texture_data || fread(texture_data,1,(size_t)bytes,f)!=(size_t)bytes)return 12;
        fclose(f);
        if(!world_textures_open(texture_data,(uint32_t)bytes,scene.triangles,&textures,0))return 13;
    }
    if(argc>=5) {
        WorldBvh saved;uint8_t old;
        f=fopen(argv[4],"rb");if(!f)return 14;fseek(f,0,SEEK_END);bytes=ftell(f);rewind(f);bvh_data=malloc((size_t)bytes);
        if(!bvh_data || fread(bvh_data,1,(size_t)bytes,f)!=(size_t)bytes)return 15;
        fclose(f);if(!world_bvh_open(bvh_data,(uint32_t)bytes,&scene,&bvh,0))return 16;
        saved=bvh;old=bvh_data[64+12];bvh_data[64+12]^=128;
        if(world_bvh_open(bvh_data,(uint32_t)bytes,&scene,&bvh,0) || memcmp(&saved,&bvh,sizeof(bvh)))return 17;
        bvh_data[64+12]=old;
        {
            uint8_t first[4];memcpy(first,bvh_data+bvh.index_offset,4);memcpy(bvh_data+bvh.index_offset,bvh_data+bvh.index_offset+4,4);
            if(world_bvh_open(bvh_data,(uint32_t)bytes,&scene,&bvh,0) || memcmp(&saved,&bvh,sizeof(bvh)))return 18;
            memcpy(bvh_data+bvh.index_offset,first,4);
        }
    }
    if(argc==6) {
        uint8_t original[4];uint32_t x;unsigned iteration,wraps=0;
        if(!bvh_data || !texture_data)return 19;
        memcpy(original,data+scene.camera_offset+48,4);x=(uint32_t)original[0]<<24|(uint32_t)original[1]<<16|(uint32_t)original[2]<<8|original[3];
        for(iteration=0;iteration<260;iteration++) {
            WorldStats a={0},b={0};put_word(data+scene.camera_offset+48,x+(iteration%9)*8192u);
            if(world_render(&scene,1,80,56,color+1,depth+1,&a,0,0,&textures,WORLD_BAKED,&bvh))return 20;
            memcpy(saved_color,color+1,sizeof(saved_color));memcpy(saved_depth,depth+1,sizeof(saved_depth));wraps+=a.generation_wraps;
            if(world_render(&scene,1,80,56,color+1,depth+1,&b,0,0,&textures,WORLD_BAKED,0) || memcmp(saved_color,color+1,sizeof(saved_color)) || memcmp(saved_depth,depth+1,sizeof(saved_depth)))return 21;
            if(a.candidates+a.culled!=scene.triangles || a.cache_hits+a.transformed!=a.candidates*3)return 22;
        }
        memcpy(data+scene.camera_offset+48,original,4);if(!wraps)return 23;
        printf("PASS moving-camera260-frame color/depth parity across %u generation rollovers\n",wraps);
    }
    for(mode=0;mode<(texture_data?3u:1u);mode++)for(width=80;width<=160;width+=80)for(views=1;views<=2;views++)for(camera=0;camera<2;camera++) {
        WorldStats stats={0};char name[1024];unsigned result;
        unsigned height=(width==160?112:56)/views;
        memset(color,0xa5,sizeof(color));memset(depth,0xa5,sizeof(depth));
        if(world_render(&scene,camera,0,height,color+1,depth+1,&stats,0,0,texture_data?&textures:0,mode,bvh_data?&bvh:0)!=1)return 10;
        result=(unsigned)world_render(&scene,camera,width,height,color+1,depth+1,&stats,0,0,texture_data?&textures:0,mode,bvh_data?&bvh:0);
        if(result){fprintf(stderr,"render failure %u views %u camera %u\n",result,views,camera);return 5;}
        if(color[0]!=0xa5 || depth[0]!=0xa5a5)return 6;
        for(i=width*height+1;i<160*112+2;i++)if(color[i]!=0xa5 || depth[i]!=0xa5a5)return 6;
        snprintf(name,sizeof(name),"%s/reference-m%u-w%u-v%u-c%u.bin",argv[2],mode,width,views,camera);f=fopen(name,"wb");if(!f)return 7;fwrite(color+1,1,width*height,f);fclose(f);
        snprintf(name,sizeof(name),"%s/reference-m%u-w%u-v%u-c%u.depth",argv[2],mode,width,views,camera);f=fopen(name,"wb");if(!f)return 7;fwrite(depth+1,sizeof(uint16_t),width*height,f);fclose(f);
        printf("mode=%u width=%u views=%u camera=%u surfaces=%u empty=%u projected=%u degenerate=%u unique=%u written=%u textured=%u fallback=%u\n",mode,width,views,camera,stats.source_triangles,stats.empty,stats.projected,stats.degenerate,stats.unique,stats.raster.written,stats.textured,stats.fallback);
    }
    free(bvh_data);free(texture_data);free(data);return 0;
}

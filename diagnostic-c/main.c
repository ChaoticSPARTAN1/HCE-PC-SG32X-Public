#include <stdint.h>
#include "port/registry.h"
#include "port/platform.h"
#include "port/renderer.h"
#include "font.h"

#define WIDTH 320u
#define HEIGHT 224u
static volatile uint16_t *const framebuffer=(volatile uint16_t *)0x24000000u;
static volatile uint8_t *const pixels=(volatile uint8_t *)0x24000200u;
static volatile uint16_t *const video=(volatile uint16_t *)0x20004100u;
static const uint16_t palette[16]={0,0x0800,0x1800,0x2842,0x2108,0x7fff,0x7fe0,0x03ff,
                                  0x001f,0x03e0,0x7c00,0x03ff,0x7fe0,0x7c1f,0x4210,0x7fff};
volatile uint32_t diagnostic_results;

static void box(unsigned x,unsigned y,unsigned width,unsigned height,uint8_t color)
{
    unsigned row,col;
    for(row=y;row<y+height;row++)
        for(col=x;col<x+width;col++) pixels[row*WIDTH+col]=color;
}

static void text(unsigned x,unsigned y,const char *message,uint8_t color,unsigned scale)
{
    while(*message) {
        unsigned row,col;
        unsigned char letter=(unsigned char)*message++;
        for(row=0;row<7;row++) for(col=0;col<5;col++)
            if(font[letter][row] & (16u>>col)) box(x+col*scale,y+row*scale,scale,scale,color);
        x+=6*scale;
    }
}

static unsigned registry_check(void)
{
    unsigned i;
    const PortMap *map=0;
    const PortNamedId *named=0;
    PortConfig config={0,0,255,0,{PORT_PAD_THREE,PORT_PAD_SIX},1};
    for(i=0;i<PORT_MAP_COUNT;i++)
        if(port_map_get((uint16_t)i,&map)!=PORT_OK || map->id!=i || !map->cache_id || !map->label) return 0;
    if(port_map_get(PORT_MAP_COUNT,&map)!=PORT_INVALID_ARGUMENT || map->id!=PORT_MAP_COUNT-1) return 0;
    for(i=0;i<PORT_WEAPON_COUNT;i++) if(port_weapon_get((uint16_t)i,&named)!=PORT_OK || named->id!=i) return 0;
    for(i=0;i<PORT_VEHICLE_VARIANTS;i++) if(port_vehicle_get((uint16_t)i,&named)!=PORT_OK || named->id!=i) return 0;
    for(i=0;i<PORT_GRENADE_COUNT;i++) if(port_grenade_get((uint16_t)i,&named)!=PORT_OK || named->id!=i) return 0;
    if(port_config_validate(&config)!=PORT_OK) return 0;
    config.vehicle_sprites_required=0;
    return port_config_validate(&config)==PORT_INVALID_ARGUMENT;
}

static unsigned roster_check(void)
{
    PortRoster roster={{{PORT_HUMAN,0,0,0},{PORT_BOT,0,0,0},{PORT_BOT,0,0,0},{PORT_BOT,0,0,0}},PORT_PLAY};
    uint8_t views=0;
    if(port_roster_validate(&roster,&views)!=PORT_OK || views!=1) return 0;
    roster.slots[1].kind=PORT_HUMAN;roster.slots[1].port=1;
    if(port_roster_validate(&roster,&views)!=PORT_OK || views!=2) return 0;
    roster.slots[1].port=0;views=0xa5;
    if(port_roster_validate(&roster,&views)!=PORT_INVALID_ARGUMENT || views!=0xa5) return 0;
    roster.slots[0].kind=PORT_BOT;roster.slots[1].kind=PORT_BOT;
    if(port_roster_validate(&roster,&views)!=PORT_INVALID_ARGUMENT) return 0;
    roster.mode=PORT_TEST_ATTRACT;
    return port_roster_validate(&roster,&views)==PORT_OK && views==0;
}

static unsigned unsupported_check(void)
{
    PortPlatformResult platform={0x12345678,0x9abcdef0};
    PortRendererResult renderer={0x12345678,0x9abcdef0};
    if(port_platform_boot(0,0,&platform)!=PORT_NOT_IMPLEMENTED ||
       platform.sequence!=0x12345678 || platform.produced!=0x9abcdef0) return 0;
    return port_renderer_initialize(0,0,&renderer)==PORT_NOT_IMPLEMENTED &&
           renderer.sequence==0x12345678 && renderer.produced==0x9abcdef0;
}

static void initialize_bank(uint32_t results)
{
    unsigned i,top,x,y;
    uint8_t background=results==7 ? 1 : 8;
    for(i=0;i<HEIGHT;i++) framebuffer[i]=(uint16_t)(256+i*160);
    for(i=0;i<WIDTH*HEIGHT;i++) pixels[i]=background;
    for(top=0;top<HEIGHT;top+=112) {
        uint8_t accent=top ? 7 : 6;
        box(0,top,WIDTH,2,accent);
        for(x=0;x<WIDTH;x+=16) box(x,top+2,1,108,3);
        for(y=top+16;y<top+112;y+=16) box(0,y,WIDTH,1,3);
        text(16,top+10,"32X NATIVE C",accent,2);
        text(16,top+32,top ? "SH2 C FRAMEBUFFER - REGION B" : "SH2 C FRAMEBUFFER - REGION A",5,1);
        text(16,top+44,results&1 ? "REGISTRY PASS - 19 MAP IDS" : "REGISTRY FAIL",5,1);
        text(16,top+58,(results&6)==6 ? "ROSTER PASS - STUBS CLOSED" : "ROSTER OR STUB CHECK FAIL",5,1);
        text(16,top+81,"FRAME BINARY - LSB LEFT",14,1);
        text(16,top+102,"NO GAME ASSETS - NO GAME FPS CLAIM",14,1);
        box(16,top+70,192,8,2);box(16,top+90,288,8,2);
        for(i=0;i<8;i++) box(224+i*10,top+68,10,12,(uint8_t)(8+i));
    }
}

static void dynamic_picture(uint32_t frame)
{
    unsigned bit,top;
    for(top=0;top<HEIGHT;top+=112) {
        for(bit=0;bit<16;bit++) box(16+bit*12,top+70,8,8,(uint8_t)(4+((frame>>bit)&1)));
        box(16,top+90,288,8,2);
        box(16+(frame&127)*2,top+90,8,8,(uint8_t)(top ? 7 : 6));
    }
}

static unsigned flip(unsigned bank)
{
    while(video[5]&0x8000) {}
    while(!(video[5]&0x8000)) {}
    bank^=1;video[5]=(uint16_t)bank;
    while((video[5]&1)!=bank) {}
    return bank;
}

void diagnostic_main(void)
{
    volatile uint16_t *const colors=(volatile uint16_t *)0x20004200u;
    unsigned i,bank=0;
    uint32_t frame=0;
    diagnostic_results=registry_check() | (roster_check()<<1) | (unsupported_check()<<2);
#ifdef DIAGNOSTIC_FORCE_TEST_FAILURE
    diagnostic_results=0;
#endif
    for(i=0;i<16;i++) colors[i]=palette[i];
    video[0]=1;
    initialize_bank(diagnostic_results);bank=flip(bank);
    initialize_bank(diagnostic_results);
    for(;;) {dynamic_picture(frame++);bank=flip(bank);}
}

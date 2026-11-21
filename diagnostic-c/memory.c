#include <stddef.h>

/* Compiler-requested RAM copy support; no allocator or standard library. */
void *memcpy(void *destination,const void *source,size_t bytes)
{
    unsigned char *out=(unsigned char *)destination;
    const unsigned char *in=(const unsigned char *)source;
    size_t i;
    for(i=0;i<bytes;i++) out[i]=in[i];
    return destination;
}

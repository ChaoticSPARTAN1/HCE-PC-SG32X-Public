#include <stddef.h>
void *memcpy(void *destination,const void *source,size_t bytes)
{unsigned char *out=destination;const unsigned char *in=source;size_t i;for(i=0;i<bytes;i++)out[i]=in[i];return destination;}
void *memset(void *destination,int value,size_t bytes)
{unsigned char *out=destination;size_t i;for(i=0;i<bytes;i++)out[i]=(unsigned char)value;return destination;}

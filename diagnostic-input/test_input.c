#include <assert.h>
#include <string.h>
#include "input.h"
static void rejected(volatile uint16_t *mailbox,PadReader *reader,PadSnapshot *out,PadStatus expected)
{
 PadReader previous=*reader;PadSnapshot before=*out;
 assert(pad_mailbox_read(mailbox,reader,out)==expected);
 assert(memcmp(reader,&previous,sizeof(previous))==0);
 assert(memcmp(out,&before,sizeof(before))==0);
}
int main(void)
{
 volatile uint16_t mailbox[8]={0};PadReader reader={0};PadSnapshot sample={0};
 rejected(mailbox,&reader,&sample,PAD_SAMPLE_WAIT);
 mailbox[0]=1;rejected(mailbox,&reader,&sample,PAD_SAMPLE_WAIT);
 mailbox[0]=2;mailbox[1]=PAD_A;mailbox[2]=PAD_X;mailbox[3]=0x0306;mailbox[5]=0x0306;
 assert(pad_mailbox_read(mailbox,&reader,&sample)==PAD_SAMPLE_OK);
 assert(sample.ports[0].pressed==PAD_A && sample.ports[1].pressed==PAD_X);
 assert(sample.ports[0].detected==3 && sample.ports[1].effective==6);
 rejected(mailbox,&reader,&sample,PAD_SAMPLE_WAIT);
 mailbox[0]=4;mailbox[1]=PAD_A|PAD_START;mailbox[2]=0;
 assert(pad_mailbox_read(mailbox,&reader,&sample)==PAD_SAMPLE_OK);
 assert(sample.ports[0].pressed==PAD_START && sample.ports[0].released==0);
 assert(sample.ports[1].released==PAD_X && sample.ports[1].pressed==0);
 mailbox[0]=6;mailbox[1]=0;mailbox[3]=0x0006;mailbox[5]=0x0006;
 assert(pad_mailbox_read(mailbox,&reader,&sample)==PAD_SAMPLE_OK);
 assert(sample.ports[0].released==(PAD_A|PAD_START));
 mailbox[0]=8;mailbox[1]=PAD_A;rejected(mailbox,&reader,&sample,PAD_SAMPLE_INVALID);
 mailbox[1]=0;mailbox[3]=0x0406;rejected(mailbox,&reader,&sample,PAD_SAMPLE_INVALID);
 mailbox[3]=0x0306;rejected(mailbox,&reader,&sample,PAD_SAMPLE_INVALID);
 mailbox[5]=0x0306;mailbox[1]=PAD_X;rejected(mailbox,&reader,&sample,PAD_SAMPLE_INVALID);
 mailbox[1]=0;mailbox[2]=0x8000;rejected(mailbox,&reader,&sample,PAD_SAMPLE_INVALID);
 mailbox[2]=0;mailbox[6]=1;
 assert(pad_mailbox_read(mailbox,&reader,&sample)==PAD_SAMPLE_OK && sample.service_error==1);
 reader.last_sequence=65534;mailbox[0]=0;
 assert(pad_mailbox_read(mailbox,&reader,&sample)==PAD_SAMPLE_OK && sample.sequence==0);
 assert(pad_mailbox_read(0,&reader,&sample)==PAD_SAMPLE_INVALID);
 assert(pad_mailbox_read(mailbox,0,&sample)==PAD_SAMPLE_INVALID);
 assert(pad_mailbox_read(mailbox,&reader,0)==PAD_SAMPLE_INVALID);
 assert(pad_mailbox_override(mailbox,0,3)==PAD_SAMPLE_OK && mailbox[4]==0x0300);
 assert(pad_mailbox_override(mailbox,1,6)==PAD_SAMPLE_OK && mailbox[4]==0x0306);
 assert(pad_mailbox_override(mailbox,0,0)==PAD_SAMPLE_OK && mailbox[4]==0x0006);
 assert(pad_mailbox_override(mailbox,2,3)==PAD_SAMPLE_INVALID && mailbox[4]==0x0006);
 assert(pad_mailbox_override(mailbox,1,4)==PAD_SAMPLE_INVALID && mailbox[4]==0x0006);
 assert(pad_mailbox_override(0,0,0)==PAD_SAMPLE_INVALID);
 return 0;
}

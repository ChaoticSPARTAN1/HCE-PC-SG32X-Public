#include "input.h"
static int capability(unsigned value)
{
 return value==0 || value==3 || value==6;
}
PadStatus pad_mailbox_read(volatile const uint16_t *mailbox, PadReader *reader, PadSnapshot *out)
{
 unsigned attempt,p;
 if(!mailbox || !reader || !out) return PAD_SAMPLE_INVALID;
 for(attempt=0;attempt<4;attempt++) {
  PadSnapshot next={0}; uint16_t detected,effective,after;
  next.sequence=mailbox[0];
  if(next.sequence&1u) continue;
  next.ports[0].held=mailbox[1]; next.ports[1].held=mailbox[2];
  detected=mailbox[3]; effective=mailbox[5]; next.service_error=mailbox[6];
  after=mailbox[0];
  if(after!=next.sequence || (after&1u)) continue;
  if(!next.sequence && !reader->initialized) return PAD_SAMPLE_WAIT;
  if(reader->initialized && next.sequence==reader->last_sequence) return PAD_SAMPLE_WAIT;
  for(p=0;p<2;p++) {
   unsigned shift=p?0u:8u;
   next.ports[p].detected=(uint8_t)(detected>>shift);
   next.ports[p].effective=(uint8_t)(effective>>shift);
   if(!capability(next.ports[p].detected) || !capability(next.ports[p].effective) ||
      (next.ports[p].held & 0xf000u) ||
      (next.ports[p].effective!=6 && (next.ports[p].held & 0xff00u)) ||
      (!next.ports[p].detected && (next.ports[p].effective || next.ports[p].held)) ||
      (next.ports[p].detected && !next.ports[p].effective))
    return PAD_SAMPLE_INVALID;
   next.ports[p].pressed=(uint16_t)(next.ports[p].held & ~reader->previous[p]);
   next.ports[p].released=(uint16_t)(reader->previous[p] & ~next.ports[p].held);
  }
  *out=next;reader->last_sequence=next.sequence;reader->initialized=1;
  for(p=0;p<2;p++) reader->previous[p]=next.ports[p].held;
  return PAD_SAMPLE_OK;
 }
 return PAD_SAMPLE_WAIT;
}
PadStatus pad_mailbox_override(volatile uint16_t *mailbox, unsigned port, unsigned kind)
{
 uint16_t current;
 if(!mailbox || port>1 || !capability(kind)) return PAD_SAMPLE_INVALID;
 current=mailbox[4];
 if(port==0) current=(uint16_t)((current&255u)|(kind<<8));
 else current=(uint16_t)((current&0xff00u)|kind);
 mailbox[4]=current;return PAD_SAMPLE_OK;
}

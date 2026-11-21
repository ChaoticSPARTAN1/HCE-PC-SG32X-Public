#ifndef PAD_INPUT_H
#define PAD_INPUT_H
#include <stdint.h>
enum { PAD_UP=1u, PAD_DOWN=2u, PAD_LEFT=4u, PAD_RIGHT=8u,
 PAD_B=16u, PAD_C=32u, PAD_A=64u, PAD_START=128u,
 PAD_Z=256u, PAD_Y=512u, PAD_X=1024u, PAD_MODE=2048u };
typedef enum { PAD_SAMPLE_OK=0, PAD_SAMPLE_WAIT, PAD_SAMPLE_INVALID } PadStatus;
typedef struct { uint16_t held, pressed, released; uint8_t detected, effective; } PadPort;
typedef struct { uint16_t sequence, service_error; PadPort ports[2]; } PadSnapshot;
typedef struct { uint16_t last_sequence, previous[2]; uint8_t initialized; } PadReader;
/* Zero-initialize reader. mailbox points to uncached 16-bit COMM registers.
   68000 writes sequence odd, payload, then even. Four bounded read attempts.
   Output and reader remain unchanged on WAIT/INVALID. Snapshot button bits are
   physical protocol bits, not gameplay actions. No commercial model detection. */
PadStatus pad_mailbox_read(volatile const uint16_t *mailbox, PadReader *reader, PadSnapshot *out);
/* Single SH2 command writer owns this read/modify/write register. 0=automatic,
   3/6=manual capability. Missing pad stays missing. Forced six on detected three
   does not synthesize extended buttons. No device write outside controller I/O. */
PadStatus pad_mailbox_override(volatile uint16_t *mailbox, unsigned port, unsigned kind);
#endif

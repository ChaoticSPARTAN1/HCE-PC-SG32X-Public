#ifndef SCAN_EDGES_H
#define SCAN_EDGES_H
#include <stdint.h>
typedef enum {SCAN_OK=0,SCAN_INVALID,SCAN_RANGE,SCAN_DONE} ScanStatus;
typedef struct {int32_t quotient,step,value,delta,direction;uint32_t remainder,step_remainder,denominator;} ScanEdge;
typedef struct {ScanEdge edges[3];uint32_t tag,width,remaining;} ScanEdges;
/* e + dx*x + dy*y >= 0 at integer sample offsets. Bias top-left edges before
   preparation. Prepared storage is private mutable traversal state, not an
   asset format. All rows plus the final advance must fit signed int32 e. */
ScanStatus scan_edges_prepare(const int32_t e[3],const int32_t dx[3],const int32_t dy[3],
                              unsigned width,unsigned height,ScanEdges *out);
/* Half-open [left,right), relative to the prepared bounding rectangle. Empty
   rows return [0,0). No division or per-pixel edge walk occurs here. */
ScanStatus scan_edges_next(ScanEdges *state,int32_t *left,int32_t *right);
#endif

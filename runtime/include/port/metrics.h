#ifndef PORT_METRICS_H
#define PORT_METRICS_H
#include "types.h"
enum { PORT_METRICS_WINDOW=128 };
typedef struct {
 uint32_t samples_us[PORT_METRICS_WINDOW],profile_key,count,next,last_frame_id;
 uint64_t completed;
} PortMetricsWindow;
typedef struct {
 PortMetricsWindow windows[2];
 uint32_t tag,pending_frame_id,pending_profile_key;
 uint8_t pending_views,active;
} PortMetricsState;
typedef struct {
 uint32_t profile_key,samples,p50_us,p95_us,p99_us,max_us;
 uint32_t missed_30fps,missed_15fps,deadline_30fps_us,deadline_15fps_us;
 uint64_t sum_us,mean_numerator,mean_denominator,fps_numerator,fps_denominator;
 uint64_t completed,evicted;
 uint8_t views,windowed;
} PortMetricsReport;
/* Caller-owned, fixed memory, no clock or hardware acceptance inference.
 * elapsed_us must cover the full frame for goal measurement, including all views
 * and waits. A profile key must identify quality, camera route and timing scope;
 * profile changes require explicit init/reset, never automatic history mixing.
 * One- and two-view windows are independent. Reports describe only the latest
 * 128 completed samples, not lifetime percentiles or a physical/game pass.
 * Deadline misses use elapsed_us * FPS > 1000000 exactly. Integer-microsecond
 * ceilings are 33333 at 30 FPS and 66666 at 15 FPS; no rounded acceptance.
 * No concurrent access or overlapping state/request/result/report objects. */
typedef struct { uint32_t frame_id; uint32_t elapsed_us; uint32_t count;
 uint16_t counter_id; uint8_t views;
 PortMetricsState *state;PortMetricsReport *report;uint32_t profile_key;
} PortMetricsRequest;
_Static_assert(sizeof(PortMetricsState)<=4096,"Bounded caller-owned metrics");
/* Init explicitly discards both windows and any pending frame. */
PortStatus port_metrics_init(PortMetricsState *state);
typedef struct { uint32_t sequence; uint32_t produced; } PortMetricsResult;
PortStatus port_metrics_frame_begin(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_frame_end(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_cpu_busy(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_cpu_wait(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_input_age(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_input_latency(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_audio_deadline(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_stream_miss(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_memory_high_water(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_stack_high_water(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_primitive_count(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_object_count(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_percentile_report(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_cadence_report(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_budget_compare(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_stress_route(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
PortStatus port_metrics_record_candidate(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result);
#endif

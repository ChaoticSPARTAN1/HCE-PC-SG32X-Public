#include "port/metrics.h"
#define METRICS_TAG UINT32_C(0x4d455431)
static void zero_bytes(void *data,unsigned count)
{volatile unsigned char *p=data;while(count--)*p++=0;}
PortStatus port_metrics_init(PortMetricsState *state)
{
 if(!state)return PORT_INVALID_ARGUMENT;
 zero_bytes(state,(unsigned)sizeof(*state));state->tag=METRICS_TAG;return PORT_OK;
}
static int valid(const PortMetricsRequest *r,const PortMetricsResult *out)
{
 unsigned i;
 if(!r || !out || !r->state || r->state->tag!=METRICS_TAG || !r->profile_key || r->views<1 || r->views>2 || r->state->active>1)return 0;
 for(i=0;i<2;i++) {
  const PortMetricsWindow *w=&r->state->windows[i];
  if(w->count>PORT_METRICS_WINDOW || w->next>=PORT_METRICS_WINDOW || w->completed<w->count ||
   (w->count && !w->profile_key))return 0;
 }
 return 1;
}
static PortStatus report(const PortMetricsRequest *r,PortMetricsResult *out)
{
 PortMetricsReport v;uint32_t sorted[PORT_METRICS_WINDOW];unsigned i,j;
 const PortMetricsWindow *w;
 if(!valid(r,out) || !r->report)return PORT_INVALID_ARGUMENT;
 w=&r->state->windows[r->views-1];
 if(!w->count || w->profile_key!=r->profile_key)return PORT_INVALID_ARGUMENT;
 zero_bytes(&v,(unsigned)sizeof(v));
 for(i=0;i<w->count;i++) {
  uint32_t value=w->samples_us[i];
  if(!value)return PORT_INVALID_ARGUMENT;
  v.sum_us+=value;v.missed_30fps+=(uint64_t)value*30u>1000000u;
  v.missed_15fps+=(uint64_t)value*15u>1000000u;
  j=i;while(j && sorted[j-1]>value){sorted[j]=sorted[j-1];j--;}sorted[j]=value;
 }
 v.profile_key=w->profile_key;v.samples=w->count;v.views=r->views;v.windowed=1;
 v.p50_us=sorted[(50*w->count+99)/100-1];v.p95_us=sorted[(95*w->count+99)/100-1];
 v.p99_us=sorted[(99*w->count+99)/100-1];v.max_us=sorted[w->count-1];
 v.mean_numerator=v.sum_us;v.mean_denominator=w->count;
 v.fps_numerator=(uint64_t)w->count*1000000u;v.fps_denominator=v.sum_us;
 v.completed=w->completed;v.evicted=w->completed-w->count;
 v.deadline_30fps_us=33333;v.deadline_15fps_us=66666;
 {volatile unsigned char *dst=(volatile unsigned char *)r->report;
  const unsigned char *src=(const unsigned char *)&v;
  for(i=0;i<sizeof(v);i++)dst[i]=src[i];}
 out->sequence=w->last_frame_id;out->produced=w->count;return PORT_OK;
}

PortStatus port_metrics_frame_begin(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
 PortMetricsState *s;PortMetricsWindow *w;(void)context;
 if(!valid(request,result) || request->elapsed_us)return PORT_INVALID_ARGUMENT;
 s=request->state;w=&s->windows[request->views-1];
 if(s->active || (w->profile_key && w->profile_key!=request->profile_key))return PORT_INVALID_ARGUMENT;
 if(w->completed==UINT64_MAX)return PORT_CAPACITY_EXCEEDED;
 s->pending_frame_id=request->frame_id;s->pending_profile_key=request->profile_key;
 s->pending_views=request->views;s->active=1;
 result->sequence=request->frame_id;result->produced=0;return PORT_OK;
}
PortStatus port_metrics_frame_end(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
 PortMetricsState *s;PortMetricsWindow *w;(void)context;
 if(!valid(request,result) || !request->elapsed_us)return PORT_INVALID_ARGUMENT;
 s=request->state;w=&s->windows[request->views-1];
 if(!s->active || s->pending_frame_id!=request->frame_id || s->pending_views!=request->views ||
  s->pending_profile_key!=request->profile_key || (w->profile_key && w->profile_key!=request->profile_key))return PORT_INVALID_ARGUMENT;
 if(w->completed==UINT64_MAX)return PORT_CAPACITY_EXCEEDED;
 w->samples_us[w->next]=request->elapsed_us;w->next=(w->next+1)%PORT_METRICS_WINDOW;
 if(w->count<PORT_METRICS_WINDOW)w->count++;
 w->completed++;w->profile_key=request->profile_key;w->last_frame_id=request->frame_id;
 s->active=0;s->pending_frame_id=s->pending_profile_key=0;s->pending_views=0;
 result->sequence=request->frame_id;result->produced=1;return PORT_OK;
}
PortStatus port_metrics_cpu_busy(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_metrics_cpu_wait(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_metrics_input_age(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_metrics_input_latency(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_metrics_audio_deadline(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_metrics_stream_miss(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_metrics_memory_high_water(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_metrics_stack_high_water(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_metrics_primitive_count(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_metrics_object_count(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_metrics_percentile_report(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
 (void)context;return report(request,result);
}
PortStatus port_metrics_cadence_report(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
 (void)context;return report(request,result);
}
PortStatus port_metrics_budget_compare(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
 (void)context;return report(request,result);
}
PortStatus port_metrics_stress_route(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}
PortStatus port_metrics_record_candidate(PortContext *context, const PortMetricsRequest *request, PortMetricsResult *result)
{
    (void)context; (void)request; (void)result;
    return PORT_NOT_IMPLEMENTED;
}

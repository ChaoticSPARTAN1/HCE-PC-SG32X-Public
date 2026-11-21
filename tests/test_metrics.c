#include <assert.h>
#include <string.h>
#include "port/metrics.h"
typedef PortStatus (*Call)(PortContext *,const PortMetricsRequest *,PortMetricsResult *);
static void rejected(Call fn,PortMetricsRequest *q,PortStatus expected)
{
 PortMetricsState saved=*q->state;PortMetricsReport report_saved=*q->report;
 PortMetricsResult result={123,456},old=result;
 assert(fn(0,q,&result)==expected);
 assert(!memcmp(&saved,q->state,sizeof(saved)) && !memcmp(&report_saved,q->report,sizeof(report_saved)) && !memcmp(&old,&result,sizeof(old)));
}
static void sample(PortMetricsRequest *q,uint32_t id,uint32_t us)
{
 PortMetricsResult out={0};q->frame_id=id;q->elapsed_us=0;
 assert(port_metrics_frame_begin(0,q,&out)==PORT_OK && out.produced==0 && out.sequence==id);
 q->elapsed_us=us;assert(port_metrics_frame_end(0,q,&out)==PORT_OK && out.produced==1 && out.sequence==id);
}
int main(void)
{
 PortMetricsState state={0};PortMetricsReport report={0};PortMetricsRequest q={0};PortMetricsResult result={0};unsigned i;
 q.state=&state;q.report=&report;q.views=1;q.profile_key=11;
 assert(sizeof(state)<=4096 && port_metrics_init(0)==PORT_INVALID_ARGUMENT);
 rejected(port_metrics_frame_begin,&q,PORT_INVALID_ARGUMENT);
 assert(port_metrics_init(&state)==PORT_OK);
 rejected(port_metrics_percentile_report,&q,PORT_INVALID_ARGUMENT);
 q.elapsed_us=1;rejected(port_metrics_frame_begin,&q,PORT_INVALID_ARGUMENT);q.elapsed_us=0;
 q.profile_key=0;rejected(port_metrics_frame_begin,&q,PORT_INVALID_ARGUMENT);q.profile_key=11;
 q.views=0;rejected(port_metrics_frame_begin,&q,PORT_INVALID_ARGUMENT);q.views=1;
 q.frame_id=7;assert(port_metrics_frame_begin(0,&q,&result)==PORT_OK);
 rejected(port_metrics_frame_begin,&q,PORT_INVALID_ARGUMENT);
 rejected(port_metrics_frame_end,&q,PORT_INVALID_ARGUMENT);
 q.elapsed_us=100;q.frame_id=8;rejected(port_metrics_frame_end,&q,PORT_INVALID_ARGUMENT);q.frame_id=7;
 q.views=2;rejected(port_metrics_frame_end,&q,PORT_INVALID_ARGUMENT);q.views=1;
 q.profile_key=12;rejected(port_metrics_frame_end,&q,PORT_INVALID_ARGUMENT);q.profile_key=11;
 assert(port_metrics_frame_end(0,&q,&result)==PORT_OK);
 rejected(port_metrics_frame_end,&q,PORT_INVALID_ARGUMENT);
 assert(port_metrics_cadence_report(0,&q,&result)==PORT_OK);
 assert(report.samples==1 && report.p50_us==100 && report.p95_us==100 && report.p99_us==100 && report.max_us==100);
 assert(report.fps_numerator==1000000 && report.fps_denominator==100 && report.mean_numerator==100 && report.mean_denominator==1);
 q.elapsed_us=0;q.profile_key=12;rejected(port_metrics_frame_begin,&q,PORT_INVALID_ARGUMENT);
 rejected(port_metrics_percentile_report,&q,PORT_INVALID_ARGUMENT);
 q.views=2;sample(&q,100,33333);sample(&q,101,33334);sample(&q,102,66666);sample(&q,103,66667);sample(&q,104,66668);
 assert(port_metrics_budget_compare(0,&q,&result)==PORT_OK);
 assert(report.samples==5 && report.profile_key==12 && report.views==2 && report.missed_30fps==4 && report.missed_15fps==2);
 assert(report.p50_us==66666 && report.p95_us==66668 && report.p99_us==66668 && report.max_us==66668);
 assert(report.deadline_30fps_us==33333 && report.deadline_15fps_us==66666 && report.sum_us==266668);
 q.views=1;q.profile_key=11;assert(port_metrics_percentile_report(0,&q,&result)==PORT_OK && report.samples==1 && report.max_us==100);
 assert(port_metrics_init(&state)==PORT_OK);sample(&q,1,1000000);
 for(i=2;i<=128;i++)sample(&q,i,i);
 assert(port_metrics_percentile_report(0,&q,&result)==PORT_OK);
 assert(report.samples==128 && report.completed==128 && !report.evicted && report.p50_us==65 && report.p95_us==123 && report.p99_us==128 && report.max_us==1000000);
 sample(&q,129,129);assert(port_metrics_cadence_report(0,&q,&result)==PORT_OK);
 assert(report.samples==128 && report.completed==129 && report.evicted==1 && report.windowed==1 && report.max_us==129 && report.sum_us==8384 && report.p50_us==65 && report.p95_us==123 && report.p99_us==128);
 for(i=0;i<300;i++)sample(&q,i,UINT32_MAX);
 assert(port_metrics_budget_compare(0,&q,&result)==PORT_OK);
 assert(report.samples==128 && report.completed==429 && report.evicted==301 && report.sum_us==(uint64_t)UINT32_MAX*128 && report.missed_30fps==128 && report.missed_15fps==128);
 state.windows[0].completed=UINT64_MAX;q.elapsed_us=0;rejected(port_metrics_frame_begin,&q,PORT_CAPACITY_EXCEEDED);
 assert(port_metrics_init(&state)==PORT_OK);q.profile_key=99;sample(&q,UINT32_MAX,1);sample(&q,0,1);
 assert(port_metrics_cadence_report(0,&q,&result)==PORT_OK && result.sequence==0 && report.completed==2);
 state.windows[0].next=128;rejected(port_metrics_frame_begin,&q,PORT_INVALID_ARGUMENT);
 assert(port_metrics_init(&state)==PORT_OK);
 rejected(port_metrics_cpu_busy,&q,PORT_NOT_IMPLEMENTED);
 assert(port_metrics_frame_begin(0,0,0)==PORT_INVALID_ARGUMENT);
 assert(port_metrics_frame_end(0,0,0)==PORT_INVALID_ARGUMENT);
 assert(port_metrics_percentile_report(0,0,0)==PORT_INVALID_ARGUMENT);
 assert(port_metrics_cadence_report(0,0,0)==PORT_INVALID_ARGUMENT);
 assert(port_metrics_budget_compare(0,0,0)==PORT_INVALID_ARGUMENT);
 return 0;
}

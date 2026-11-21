"""Apply exact normalized depth division to a frozen private source copy."""
import hashlib
def integrate(snapshot):
    path=snapshot/'runtime/view/view.c';before=path.read_text()
    after=before.replace('#include "divide.h"','#include "divide.h"\n#include "normalized.h"\n#include "depth_test.h"')
    old='fraction=fraction_q30(numerator,denominator);\n    result.raster.depth=(uint16_t)(((uint64_t)fraction*65534u+(1u<<29))>>30);'
    new='''{
        DepthNormalizedPlan plan;DepthNormalizedStatus status;uint32_t quotient;
        if(depth_normalized_plan(numerator,denominator,&plan)!=DEPTH_NORMALIZED_OK)return VIEW_RANGE;
        quotient=plan.divisor==1?(uint32_t)plan.dividend:(uint32_t)divide_positive((int64_t)plan.dividend,plan.divisor);
        status=depth_normalized_resolve(quotient,plan.uncertainty,&result.raster.depth);
        if(status==DEPTH_NORMALIZED_INVALID)return VIEW_RANGE;
        if(status==DEPTH_NORMALIZED_AMBIGUOUS){
            fraction=fraction_q30(numerator,denominator);
            result.raster.depth=(uint16_t)(((uint64_t)fraction*65534u+(1u<<29))>>30);
            depth_fallback_count++;
        }else depth_fast_count++;
    }'''
    if after.count(old)!=1:raise SystemExit('Frozen projection substitution mismatch')
    after=after.replace(old,new);path.write_text(after)
    return {'runtime/view/view.c':{'baseline_sha256':hashlib.sha256(before.encode()).hexdigest(),'integrated_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}}

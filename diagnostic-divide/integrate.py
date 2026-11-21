"""Exact, reviewable call-site substitutions in a pinned private source snapshot."""
from pathlib import Path
import hashlib
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
PATCHES={
 'runtime/raster/raster.c':[
 ('#include "raster.h"','#include "raster.h"\n#include "divide.h"'),
 ('int64_t dx=16*((int64_t)(bv-av)*(c->y-a->y)-(int64_t)(cv-av)*(b->y-a->y))/area;',
  'int64_t dx=divide_signed(16*((int64_t)(bv-av)*(c->y-a->y)-(int64_t)(cv-av)*(b->y-a->y)),area);'),
 ('int64_t dy=16*((int64_t)(b->x-a->x)*(cv-av)-(int64_t)(c->x-a->x)*(bv-av))/area;',
  'int64_t dy=divide_signed(16*((int64_t)(b->x-a->x)*(cv-av)-(int64_t)(c->x-a->x)*(bv-av)),area);'),
 ('int64_t a=(value[i]+g[i].dx*used)*65536/q0,b=(value[i]+g[i].dx*(used+length-1))*65536/q1;',
  'int64_t a=divide_signed((value[i]+g[i].dx*used)*65536,q0),b=divide_signed((value[i]+g[i].dx*(used+length-1))*65536,q1);'),
 ('pu=(int32_t)((int64_t)value[0]*65536/value[2]);','pu=(int32_t)divide_signed((int64_t)value[0]*65536,value[2]);'),
 ('pv=(int32_t)((int64_t)value[1]*65536/value[2]);','pv=(int32_t)divide_signed((int64_t)value[1]*65536,value[2]);'),
 ('eu=(int32_t)(((int64_t)value[0]+(int64_t)step[0]*(length-1))*65536/q_end);','eu=(int32_t)divide_signed(((int64_t)value[0]+(int64_t)step[0]*(length-1))*65536,q_end);'),
 ('ev=(int32_t)(((int64_t)value[1]+(int64_t)step[1]*(length-1))*65536/q_end);','ev=(int32_t)divide_signed(((int64_t)value[1]+(int64_t)step[1]*(length-1))*65536,q_end);')],
 'runtime/view/view.c':[
 ('#include "view.h"','#include "view.h"\n#include "divide.h"'),
 ('prepared.focal_x_q16=(uint32_t)(((uint64_t)viewport->width*8u*4294967296u+(uint32_t)frustum->tan_x/2)/(uint32_t)frustum->tan_x);',
  'prepared.focal_x_q16=(uint32_t)divide_unsigned((uint64_t)viewport->width*8u*4294967296u+(uint32_t)frustum->tan_x/2,(uint32_t)frustum->tan_x);'),
 ('prepared.focal_y_q16=(uint32_t)(((uint64_t)viewport->height*8u*4294967296u+(uint32_t)frustum->tan_y/2)/(uint32_t)frustum->tan_y);',
  'prepared.focal_y_q16=(uint32_t)divide_unsigned((uint64_t)viewport->height*8u*4294967296u+(uint32_t)frustum->tan_y/2,(uint32_t)frustum->tan_y);'),
 ('q=(uint64_t)(uint32_t)nearest_z*1048576u/(uint32_t)vertex->z;',
  'q=divide_unsigned((uint64_t)(uint32_t)nearest_z*1048576u,(uint32_t)vertex->z);'),
 ('rx=(int64_t)vertex->x*1048576/vertex->z;ry=(int64_t)vertex->y*1048576/vertex->z;',
  'rx=divide_signed((int64_t)vertex->x*1048576,vertex->z);ry=divide_signed((int64_t)vertex->y*1048576,vertex->z);')]
}
def integrate(snapshot):
    result={}
    for relative,substitutions in PATCHES.items():
        file=Path(snapshot)/relative;before=digest(file);text=file.read_text()
        for old,new in substitutions:
            if text.count(old)!=1:raise RuntimeError('Pinned integration context mismatch: '+relative)
            # Every substituted denominator is a previously checked positive
            # int32 area, reciprocal weight, tangent extent or camera depth.
            new=new.replace('divide_signed(', 'divide_positive(').replace('divide_unsigned(', 'divide_positive(')
            text=text.replace(old,new)
        file.write_text(text);result[relative]={'original_sha256':before,'integrated_sha256':digest(file),'substitutions':len(substitutions)}
    return result

"""Exact hybrid edge traversal substitutions in a pinned private source snapshot."""
from pathlib import Path
import hashlib
PATCHES=[('#include "divide.h"',
  '#include "divide.h"\n'
  '#include "scan_edges.h"\n'
  '#ifndef SCAN_DDA_MIN_PIXELS\n'
  '#define SCAN_DDA_MIN_PIXELS 256\n'
  '#endif'),
 ('const int32_t dy[3],int width,int height,const RasterHooks *hooks)',
  'const int32_t dy[3],int width,int height,const RasterHooks *hooks,const ScanEdges *prepared)'),
 ('int y;unsigned i;int32_t row[3]={edges[0],edges[1],edges[2]};',
  'int y;unsigned i;int32_t row[3]={edges[0],edges[1],edges[2]};ScanEdges scan;\n'
  '    if(prepared)scan=*prepared;'),
 ('int left=0,right=width;int32_t le[3]={row[0],row[1],row[2]},re[3];int64_t value[4]={0,0,0,0};\n'
  '        while(left<right && (le[0]|le[1]|le[2])<0){for(i=0;i<3;i++)le[i]+=dx[i];left++;}\n'
  '        for(i=0;i<3;i++)re[i]=row[i]+dx[i]*(right-1);\n'
  '        while(right>left && (re[0]|re[1]|re[2])<0){for(i=0;i<3;i++)re[i]-=dx[i];right--;}',
  'int left=0,right=width;int32_t le[3]={row[0],row[1],row[2]},re[3];int64_t value[4]={0,0,0,0};\n'
  '        if(prepared){if(scan_edges_next(&scan,&left,&right)!=SCAN_OK)return 0;}\n'
  '        else {\n'
  '                while(left<right && '
  '(le[0]|le[1]|le[2])<0){for(i=0;i<3;i++)le[i]+=dx[i];left++;}\n'
  '        for(i=0;i<3;i++)re[i]=row[i]+dx[i]*(right-1);\n'
  '        while(right>left && (re[0]|re[1]|re[2])<0){for(i=0;i<3;i++)re[i]-=dx[i];right--;}\n'
  '        }'),
 ('        for(i=0;i<3;i++)row[i]+=dy[i];', '        if(!prepared)for(i=0;i<3;i++)row[i]+=dy[i];'),
 ('int32_t attrs[3][3];Gradient g[4];',
  'int32_t attrs[3][3];Gradient g[4];ScanEdges prepared,scan;int use_scan;'),
 ('    a=mode==RASTER_FLAT ? 0 : (mode==RASTER_AFFINE ? 2 : 3);',
  '    use_scan=(uint32_t)(x1-x0)*(uint32_t)(y1-y0)>=SCAN_DDA_MIN_PIXELS;\n'
  '    if(use_scan){\n'
  '        '
  'if(scan_edges_prepare(e,ex,ey,(unsigned)(x1-x0),(unsigned)(y1-y0),&prepared)!=SCAN_OK){if(stats)stats->rejected++;return '
  'RASTER_RANGE;}\n'
  '        scan=prepared;\n'
  '    }\n'
  '    a=mode==RASTER_FLAT ? 0 : (mode==RASTER_AFFINE ? 2 : 3);'),
 ('wide_valid(g,a,mode,e,ex,ey,x1-x0,y1-y0,hooks)',
  'wide_valid(g,a,mode,e,ex,ey,x1-x0,y1-y0,hooks,use_scan?&prepared:0)'),
 ('        while(left<right && (le[0]|le[1]|le[2])<0) {for(i=0;i<3;i++)le[i]+=ex[i];left++;}\n'
  '        for(i=0;i<3;i++)re[i]=e[i]+ex[i]*(right-x0-1);\n'
  '        while(right>left && (re[0]|re[1]|re[2])<0) {for(i=0;i<3;i++)re[i]-=ex[i];right--;}',
  '        if(use_scan){\n'
  '            int32_t '
  'l,r;if(scan_edges_next(&scan,&l,&r)!=SCAN_OK){if(stats)stats->rejected++;return RASTER_RANGE;}\n'
  '            left=x0+l;right=x0+r;\n'
  '        } else {\n'
  '        while(left<right && (le[0]|le[1]|le[2])<0) {for(i=0;i<3;i++)le[i]+=ex[i];left++;}\n'
  '        for(i=0;i<3;i++)re[i]=e[i]+ex[i]*(right-x0-1);\n'
  '        while(right>left && (re[0]|re[1]|re[2])<0) {for(i=0;i<3;i++)re[i]-=ex[i];right--;}\n'
  '        }'),
 ('        for(i=0;i<3;i++)e[i]+=ey[i];', '        if(!use_scan)for(i=0;i<3;i++)e[i]+=ey[i];')]
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def integrate(snapshot):
    file=Path(snapshot)/"runtime/raster/raster.c";before=digest(file);text=file.read_text()
    for old,new in PATCHES:
        if text.count(old)!=1:raise RuntimeError("Pinned edge integration context mismatch")
        new=new.replace('int left=0,right=width;','int32_t left=0,right=width;')
        text=text.replace(old,new)
    file.write_text(text)
    return {"runtime/raster/raster.c":{"original_sha256":before,"integrated_sha256":digest(file),"substitutions":len(PATCHES)}}

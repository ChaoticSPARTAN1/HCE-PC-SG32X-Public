"""Apply an exact, counter-preserving hidden-triangle experiment to a snapshot."""
from pathlib import Path
import hashlib


def replace_once(text, before, after):
    if text.count(before) != 1:
        raise ValueError("Frozen source context does not match the reviewed experiment")
    return text.replace(before, after)


def integrate(snapshot: Path, executed_only=False):
    changes = {}
    for relative in ('runtime/raster/raster.h', 'runtime/raster/raster.c', 'diagnostic-divide/main.c'):
        path = snapshot / relative
        original = path.read_bytes()
        text = original.decode('utf-8').replace('\r\n', '\n')
        if relative.endswith('raster.h'):
            text = replace_once(text, 'masked,written; } RasterStats;',
                                'masked,written,occlusion_tests,occlusion_hidden,occlusion_reads; } RasterStats;')
        elif relative.endswith('raster.c'):
            insertion = '''    /* Attribute and overflow validation above is unchanged. The affine depth
       minimum over the complete bounding rectangle is a conservative bound. */
    {
        int64_t minimum=g[3].start,corners[3];unsigned xx,yy;int hidden=1;uint16_t lower;
        corners[0]=minimum+g[3].dx*(x1-x0);corners[1]=minimum+g[3].dy*(y1-y0);
        corners[2]=corners[0]+g[3].dy*(y1-y0);
        for(i=0;i<3;i++)if(corners[i]<minimum)minimum=corners[i];
        lower=minimum<0 ? 0 : (minimum>16776704 ? 65534 : (uint16_t)((uint64_t)minimum>>8));
        if(stats)stats->occlusion_tests++;
        for(yy=(unsigned)y0;hidden && yy<(unsigned)y1;yy++) {
            for(xx=(unsigned)x0;xx<(unsigned)x1;xx++) {
                if(stats)stats->occlusion_reads++;
                if(s->depth[yy*s->stride+xx]>lower){hidden=0;break;}
            }
            progress(hooks);
        }
        if(hidden) {
            /* Preserve exact coverage/depth-rejection counters without shading. */
            for(y=y0;y<y1;y++) {
                int left=x0,right=x1;int32_t le[3]={e[0],e[1],e[2]},re[3];
                while(left<right && (le[0]|le[1]|le[2])<0){for(i=0;i<3;i++)le[i]+=ex[i];left++;}
                for(i=0;i<3;i++)re[i]=e[i]+ex[i]*(right-x0-1);
                while(right>left && (re[0]|re[1]|re[2])<0){for(i=0;i<3;i++)re[i]-=ex[i];right--;}
                covered+=(uint32_t)(right-left);
                for(i=0;i<3;i++)e[i]+=ey[i];
                progress(hooks);
            }
            if(stats){stats->drawn++;stats->tested+=(uint32_t)(x1-x0)*(uint32_t)(y1-y0);
                stats->covered+=covered;stats->depth_rejected+=covered;stats->occlusion_hidden++;}
            return RASTER_OK;
        }
    }
'''
            if executed_only:
                insertion = insertion[:insertion.index('            /* Preserve exact coverage')]
                insertion += '''            if(stats){stats->drawn++;stats->tested+=(uint32_t)(x1-x0)*(uint32_t)(y1-y0);stats->occlusion_hidden++;}
            return RASTER_OK;
        }
    }
'''
            text = replace_once(text, '    progress(hooks);\n    for(y=y0;y<y1;y++) {',
                                insertion + '    progress(hooks);\n    for(y=y0;y<y1;y++) {')
        else:
            insertion = '''                {
                    uint32_t check=0x4f434331u^record_index^stats.raster.occlusion_tests^
                        stats.raster.occlusion_hidden^stats.raster.occlusion_reads;
                    packet(&timer,0x9000u+record_index*24+12,stats.raster.occlusion_hidden,stats.raster.occlusion_reads,check);
                    packet(&timer,0x9000u+record_index*24,0x4f434331u,record_index,stats.raster.occlusion_tests);
                }
'''
            text = replace_once(text, 'publish(&timer,words);',
                                '\n' + insertion + '                publish(&timer,words);')
            if executed_only:
                text = text.replace('0x4f434331u', '0x4f434332u')
        path.write_text(text, encoding='utf-8')
        changes[relative] = {'before_sha256': hashlib.sha256(original).hexdigest(),
                             'after_sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    return changes

"""Compare real emulator video pixels against the independent host execution."""
from pathlib import Path
import argparse,hashlib,json,os,struct,subprocess
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--cc',type=Path,required=True);p.add_argument('--candidate',type=Path,required=True);p.add_argument('--capture',type=Path,required=True);p.add_argument('--baseline-capture',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    out=a.output.resolve()
    if not out.is_relative_to(ROOT/'build') or (out/'pixel-receipt.json').exists():raise SystemExit('Use a new owning build output')
    out.mkdir(parents=True,exist_ok=True);candidate=a.candidate.resolve();cap=a.capture.resolve();receipt=json.loads((cap/'emulator-receipt.json').read_text());build=json.loads((candidate/'candidate-receipt.json').read_text())
    modes=build['quality_modes']
    if receipt['rom_sha256']!=build['sha256'] or receipt['final_status']!=[0x444f4e45,64*modes,72*modes]:raise SystemExit('Capture is incomplete or not bound to candidate')
    scene=candidate/'world.bin';data=scene.read_bytes()
    if digest(scene)!=build['scene_sha256']:raise SystemExit('Scene pin mismatch')
    source=candidate/'source';env=dict(os.environ);env['PATH']=str(a.cc.parent)+os.pathsep+env.get('PATH','')
    command=[str(a.cc),'-std=c11','-O2','-Wall','-Wextra','-Werror','-fsanitize=undefined','-fsanitize-undefined-trap-on-error',
             '-I',str(source/'diagnostic-raster'),'-I',str(source/'diagnostic-depth'),'-I',str(source/'runtime/depth_fraction'),'-I',str(source/'runtime/view'),'-I',str(source/'runtime/raster'),'-I',str(source/'runtime/culling'),'-I',str(source/'runtime/divide'),'-I',str(candidate),str(source/'diagnostic-depth/reference.c'),str(source/'diagnostic-depth/scene.c'),str(source/'diagnostic-depth/textures.c'),str(source/'diagnostic-depth/bvh.c'),str(source/'runtime/depth_fraction/normalized.c'),str(source/'diagnostic-depth/depth_counts.c'),str(source/'runtime/view/view.c'),str(source/'runtime/raster/raster.c'),str(source/'runtime/culling/culling.c'),str(source/'runtime/divide/divide.c'),'-o',str(out/'reference.exe')]
    reference=[str(out/'reference.exe'),str(scene),str(out)]
    if modes==3:
        texture_path=candidate/'textures.bin'
        if digest(texture_path)!=build['textures_sha256']:raise SystemExit('Texture packet pin mismatch')
        reference.append(str(texture_path));palette_data=texture_path.read_bytes();palette_offset=struct.unpack_from('>I',palette_data,28)[0];palette_count=struct.unpack_from('>I',palette_data,20)[0]
    else:palette_data=data;palette_offset=struct.unpack_from('>I',data,40)[0];palette_count=struct.unpack_from('>I',data,24)[0]
    bvh_path=candidate/'world.bvh'
    if digest(bvh_path)!=build['bvh_sha256']:raise SystemExit('Hierarchy pin mismatch')
    reference.extend([str(bvh_path),'check-cache']);subprocess.run(command,env=env,check=True)
    result=subprocess.run(reference,env=env,text=True,capture_output=True,check=True);(out/'host-reference.txt').write_text(result.stdout)
    uncull=out/'unculled';uncull.mkdir();baseline=[str(out/'reference.exe'),str(scene),str(uncull)]
    if modes==3:baseline.append(str(candidate/'textures.bin'))
    reference_result=subprocess.run(baseline,env=env,text=True,capture_output=True,check=True);(out/'unculled-reference.txt').write_text(reference_result.stdout)
    compared_buffers=0
    for file in [*out.glob('reference-*.bin'),*out.glob('reference-*.depth')]:
        if file.read_bytes()!=(uncull/file.name).read_bytes():raise SystemExit('Hierarchy changed color or depth: '+file.name)
        compared_buffers+=1
    palette=list(struct.unpack_from('>'+str(palette_count)+'H',palette_data,palette_offset))+[0]*(256-palette_count)
    # Match the pinned core's BGR555->RGB565 software-video representation.
    colors=[((c&31)*255//31,((c>>5)&31)*2*255//63,((c>>10)&31)*255//31) for c in palette]
    comparisons=[]
    for case in range(8*modes):
        record=next(r for r in receipt['records'] if r['case']==case and r['sample']==7)
        w,h,views,cam=[record[k] for k in ('width','view_height','views','camera')];scale=320//w
        image_path=cap/f'case-{case:02d}.png';im=Image.open(image_path).convert('RGB');assert im.size==(320,224)
        mode=record['quality_mode'];buffers=[(out/f'reference-m{mode}-w{w}-v{views}-c{(cam+v)&1}.bin').read_bytes() for v in range(views)]
        mismatches=0;checked=0
        for y in range(40,224):
            sy=y//scale;view=sy//h;row=sy%h
            for x in range(320):
                expected=colors[buffers[view][row*w+x//scale]];mismatches+=im.getpixel((x,y))!=expected;checked+=1
        old=Image.open(a.baseline_capture/f'case-{case:02d}.png').convert('RGB');baseline_mismatches=sum(im.getpixel((x,y))!=old.getpixel((x,y)) for y in range(40,224) for x in range(320))
        comparisons.append({'case':case,'checked_pixels':checked,'mismatches':mismatches,'baseline_mismatches':baseline_mismatches,'png_sha256':digest(image_path)})
    report={'rom_sha256':build['sha256'],'scene_sha256':build['scene_sha256'],'bvh_sha256':build['bvh_sha256'],'capture_receipt_sha256':digest(cap/'emulator-receipt.json'),'baseline_capture_receipt_sha256':digest(a.baseline_capture/'emulator-receipt.json'),'host_compiler_sha256':digest(a.cc),'host_reference_stdout_sha256':digest(out/'host-reference.txt'),'color_depth_baseline_buffers_compared':compared_buffers,'moving_camera_generation_wrap_check':True,'comparisons':comparisons,'excluded':'Top40rows contain diagnostic labels/counter; all remaining58880pixels percase checked exactly','status':'PASS' if all(c['mismatches']==c['baseline_mismatches']==0 for c in comparisons) else 'FAIL'}
    (out/'pixel-receipt.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
    if report['status']!='PASS':raise SystemExit('Target/host pixel mismatch')
if __name__=='__main__':main()

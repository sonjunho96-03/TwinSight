"""Compare local YOLO checkpoints on CPU. See docs/validation.md for inputs."""
import argparse
from pathlib import Path
import os

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pair', nargs='?', default='team', choices=['team', 'coco'])
    args = parser.parse_args()

if not os.environ.get('TWINSIGHT_DATA_DIR'):
    raise SystemExit('Set TWINSIGHT_DATA_DIR to the folder containing files/ and yolo_data/.')
base = Path(os.environ['TWINSIGHT_DATA_DIR']).expanduser().resolve()
weights = base / 'files'
dataset = base / 'yolo_data'
model_files = {'team_n': weights / 'parts_v2.pt', 'team_s': weights / 'part_s_v2.pt',
               'coco_n': weights / 'yolov8n.pt', 'coco_s': weights / 'yolov8s.pt'}
if not weights.is_dir() or not (dataset / 'images/val').is_dir() or not (dataset / 'labels/val').is_dir():
    raise SystemExit('Check TWINSIGHT_DATA_DIR. Expected files/, yolo_data/images/val/ and yolo_data/labels/val/.')

ROOT = Path(__file__).resolve().parent / 'local'
ROOT.mkdir(exist_ok=True)
os.environ.update(YOLO_CONFIG_DIR=str(ROOT/'config'),YOLO_OFFLINE='true',YOLO_AUTOINSTALL='false',
                  YOLO_VERBOSE='false',MPLCONFIGDIR=str(ROOT/'mpl'), OMP_NUM_THREADS='4',
                  MKL_NUM_THREADS='4',OPENBLAS_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1',
                  CUDA_VISIBLE_DEVICES='-1')
for key in ('YOLO_CONFIG_DIR','MPLCONFIGDIR'):
    Path(os.environ[key]).mkdir(exist_ok=True)
os.chdir(ROOT)
import hashlib, json, time, csv, platform, random
from zipfile import ZipFile
import pickletools
import cv2
import numpy as np
import torch
import torch.nn as nn
import torchvision
import ultralytics
from ultralytics.nn.tasks import DetectionModel
from ultralytics.nn.modules import Conv, C2f, Bottleneck, SPPF, Concat, Detect, DFL
from ultralytics.utils.nms import non_max_suppression
from ultralytics.data.augment import LetterBox
torch.set_num_threads(4)
torch.set_num_interop_threads(1)
cv2.setNumThreads(1)
torch.manual_seed(7)
allowed = [DetectionModel,set,nn.Sequential,Conv,nn.Conv2d,nn.BatchNorm2d,
           nn.SiLU,C2f,nn.ModuleList,Bottleneck,SPPF,nn.MaxPool2d,nn.Upsample,Concat,Detect,DFL]
def load_pt(path):
    if not path.is_file():
        raise SystemExit(f'Missing local checkpoint in files/: {path.name}')
    with ZipFile(path) as z:
        pk=next(n for n in z.namelist() if n.endswith('/data.pkl'))
        allowed_names={f'{m.__module__} {m.__name__}' for m in allowed}
        allowed_names.update(['__builtin__ set','collections OrderedDict','torch._utils _rebuild_tensor_v2',
                              'torch._utils _rebuild_parameter','torch HalfStorage','torch LongStorage','torch FloatStorage','torch Size'])
        for op,v,p in pickletools.genops(z.read(pk)):
            if op.name=='GLOBAL' and v not in allowed_names:
                raise ValueError(v)
            if op.name in ('INST','STACK_GLOBAL','EXT1','EXT2','EXT4','OBJ'):
                raise ValueError(op)
    with torch.serialization.safe_globals(allowed):
        state=torch.load(path,map_location='cpu',weights_only=True)
    model=state['model'].float().eval()
    pars=sum(p.numel() for p in model.parameters())
    meta={'file':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
          'classes':len(model.names),'parameters':pars,
          'source':Path(str(state.get('train_args',{}).get('model'))).name}
    model.fuse(verbose=False)
    print(meta,flush=True)
    return model,meta

def dataset_items():
    letterbox=LetterBox(new_shape=(640,640),auto=False,scaleup=True,stride=32)
    paths=sorted((dataset/'images'/'val').glob('*.jpg'))
    if len(paths) != 91:
        raise SystemExit(f'Expected the 91 validation images, found {len(paths)}.')
    random.Random(7).shuffle(paths)
    items=[]
    descriptor=hashlib.sha256()
    for p in paths:
        f=(dataset/'labels'/'val'/(p.stem+'.txt'))
        descriptor.update(p.read_bytes())
        descriptor.update(f.read_bytes())
        im=cv2.imread(str(p))
        h,w=im.shape[:2]
        r=640/max(h,w)
        xpad,ypad=round((640-round(r*w))/2-0.1),round((640-round(r*h))/2-0.1)
        img=letterbox(image=im)
        truth=f.read_text().strip()
        lab=None
        if truth:
            k,x,y,bw,bh=map(float,truth.split())
            lab=(int(k),np.array([(x-bw/2)*w*r+xpad,(y-bh/2)*h*r+ypad,
                                  (x+bw/2)*w*r+xpad,(y+bh/2)*h*r+ypad]))
        image=torch.from_numpy(np.ascontiguousarray(img[:,:,::-1].transpose(2,0,1))).unsqueeze(0).float()/255.
        items.append((p.stem,image,lab))
    if sum(row[2] is not None for row in items) != 88:
        raise SystemExit('Expected 88 single-item labels and 3 empty labels.')
    return items,descriptor.hexdigest()

@torch.inference_mode()
def run(pair):
    models,metadata={},{}
    for key in (pair+'_n',pair+'_s'):
        models[key],metadata[key]=load_pt(model_files[key])
    items,sha=dataset_items()
    print('Validation',len(items),sha,flush=True)
    for k in range(10):
        for name,m in models.items():
            pred=m(items[k][1])
            assert pred[0].shape==(1,4+metadata[name]['classes'],8400),pred[0].shape
            non_max_suppression(pred,conf_thres=.25,iou_thres=.7,agnostic=True)
    rows=[]
    for i,(fname,x,lab) in enumerate(items):
        names=list(models)
        if i%2:names.reverse()
        for name in names:
            m=models[name]
            start=time.perf_counter_ns()
            raw=m(x)
            end=time.perf_counter_ns()
            row={'id':fname,'model':name,'latency_ms':round((end-start)*1e-6,4)}
            if pair=='team':
                pred=non_max_suppression(raw,conf_thres=.25,iou_thres=.7,agnostic=True)[0].numpy()
                best,match,cls=0.,False,False
                if lab is not None and len(pred):
                    cl,gt=lab
                    area=lambda a:np.prod(np.maximum(0.,a[...,2:4]-a[...,:2]),axis=-1)
                    inter=np.prod(np.maximum(0.,np.minimum(pred[:,2:4],gt[2:])-np.maximum(pred[:,:2],gt[:2])),axis=-1)
                    iou=inter/(area(pred)+area(gt)-inter+1e-12)
                    best=float(iou.max())
                    match=bool(best>=.5)
                    cls=bool(((iou>=.5)&(pred[:,5]==cl)).any()) if name=='team_n' else False
                row.update(gt=int(lab is not None),qty=len(pred),best_iou=round(best,6),tp=int(match),
                           fp=len(pred)-int(match),fn=int(lab is not None)-int(match),
                           correct_qty=int(len(pred)==int(lab is not None)),
                           class_tp=int(cls) if name=='team_n' else '')
            rows.append(row)
    with (ROOT/(pair+'.csv')).open('w',newline='',encoding='utf8') as f:
        out=csv.DictWriter(f,list(rows[0]))
        out.writeheader()
        out.writerows(rows)
    for name,meta in metadata.items():
        result=[r for r in rows if r['model']==name]
        x=np.array([r['latency_ms'] for r in result])
        meta.update(images=len(x),mean_ms=round(float(x.mean()),3),median_ms=round(float(np.median(x)),3),p90_ms=round(float(np.percentile(x,90)),3))
        if pair=='team':
            for k in ('gt','tp','fp','fn','correct_qty','class_tp'):
                if result[0][k]!='':meta[k]=sum(r[k] for r in result)
            meta['empty_fp_images']=sum(1 for r in result if not r['gt'] and r['qty'])
    output={'settings':{'Python':platform.python_version(),'torch':torch.__version__,'torchvision':torchvision.__version__,
                        'ultralytics':ultralytics.__version__,'numpy':np.__version__,'OpenCV':cv2.__version__,
                        'device':'CPU','dtype':'fp32','intra':4,'interop':1,'warmup':10,'batch':1,'size':640,
                        'conf':.25,'nms_iou':.7,'agnostic_nms':True,'evaluation_iou':.5,
                        'validation_sha256':sha,'timing':'model forward only (fused, including head decode)'},
            'models':metadata}
    with (ROOT/(pair+'.json')).open('w') as f:json.dump(output,f,indent=2)
    print(json.dumps(output,indent=2),flush=True)
if __name__=='__main__':
    run(args.pair)

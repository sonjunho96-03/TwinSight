"""Separate CPU experiment on the team's own validation photos, YOLOv8n then YOLOv8s."""
from paired import (ROOT, LetterBox, csv, cv2, dataset, dataset_items, json,
                    load_pt, model_files, non_max_suppression, np, torch)
import math
conf=.5
nms_iou=.7
letter=LetterBox(new_shape=(640,640),auto=False,scaleup=True,stride=32)

def infer(model,img):
    h,w=img.shape[:2]
    ratio=640/max(h,w)
    pad_x,pad_y=round((640-round(w*ratio))/2-.1),round((640-round(h*ratio))/2-.1)
    x=letter(image=img)
    x=torch.from_numpy(np.ascontiguousarray(x[:,:,::-1].transpose(2,0,1))).unsqueeze(0).float()/255.
    pred=non_max_suppression(model(x),conf_thres=conf,iou_thres=nms_iou,agnostic=True)[0].numpy().copy()
    pred[:,[0,2]]=np.clip((pred[:,[0,2]]-pad_x)/ratio,0,w)
    pred[:,[1,3]]=np.clip((pred[:,[1,3]]-pad_y)/ratio,0,h)
    return pred

def score(xy,lab):
    if not len(xy) or lab is None:
        return 0.
    area=lambda a:np.prod(np.maximum(0.,a[...,2:4]-a[...,:2]),axis=-1)
    inter=np.prod(np.maximum(0.,np.minimum(xy[:,2:4],lab[2:])-np.maximum(xy[:,:2],lab[:2])),axis=-1)
    return float(np.max(inter/(area(xy)+area(lab)-inter+1e-12)))

def region(pad,h,w,q):
    if pad is None:return 0,0,w,h
    a,b,c,d=q
    x=(c-a)*pad
    y=(d-b)*pad
    return max(0,math.floor(a-x)),max(0,math.floor(b-y)),min(w,math.ceil(c+x)),min(h,math.ceil(d+y))

@torch.inference_mode()
def compare():
    n,meta_n=load_pt(model_files['team_n'])
    s,meta_s=load_pt(model_files['team_s'])
    items,digest=dataset_items()
    print('Photos',len(items),digest,flush=True)
    rows=[]
    requested,skipped_empty,skipped_other=0,0,0
    modes={'full':None,'crop':0.,'margin10':.1}
    for idx,(stem,_,_) in enumerate(items):
        img=cv2.imread(str(dataset/'images'/'val'/(stem+'.jpg')))
        h,w=img.shape[:2]
        truth=(dataset/'labels'/'val'/(stem+'.txt')).read_text().strip()
        target=None
        if truth:
            cls,x,y,bw,bh=map(float,truth.split())
            target=np.array([(x-bw/2)*w,(y-bh/2)*h,(x+bw/2)*w,(y+bh/2)*h])
        pre=infer(n,img)
        if len(pre)!=1:
            if not truth and not len(pre):skipped_empty+=1
            else:skipped_other+=1
            continue
        requested+=1
        n_iou=score(pre,target)
        matched=int(n_iou>=.5 and int(cls)==int(pre[0,5]))
        for mode,pad in modes.items():
            left,top,right,bottom=region(pad,h,w,pre[0,:4])
            y=infer(s,img[top:bottom,left:right])
            y[:,[0,2]]+=left
            y[:,[1,3]]+=top
            s_iou=score(y,target)
            rows.append(dict(id=stem,condition=mode,left=left,top=top,right=right,bottom=bottom,n_iou=round(n_iou,6),
                             n_tp=matched,s_qty=len(y),s_iou=round(s_iou,6),s_qty_ok=int(len(y)==1),
                             s_loc_ok=int(len(y)==1 and s_iou>=.5)))
        if requested%25==0: print('Checked',requested,flush=True)
    outcome={'settings':{'validation_sha256':digest,'n':meta_n,'s':meta_s,'conf':conf,'nms_iou':nms_iou,
                         'class_agnostic_nms':True,'comparison_iou':.5,'size':640,'device':'CPU FP32',
                         'requested':requested,'empty_bypassed':skipped_empty,'other_bypassed':skipped_other,
                         'padding_fraction_of_width_and_height_per_side':modes},'result':{}}
    for k in modes:
        sub=[r for r in rows if r['condition']==k]
        summary={'n_tp':sum(r['n_tp'] for r in sub),
                 'n_bad':sum(1-r['n_tp'] for r in sub),
                 's_zero':sum(r['s_qty']==0 for r in sub),'s_one':sum(r['s_qty']==1 for r in sub),'s_multiple':sum(r['s_qty']>1 for r in sub)}
        for field in ('s_qty_ok','s_loc_ok'):
            summary[field]={'tp_keep':sum(r[field] and r['n_tp'] for r in sub),
                            'tp_drop':sum(not r[field] and r['n_tp']==1 for r in sub),
                            'bad_keep':sum(r[field] and r['n_tp']==0 for r in sub),
                            'bad_drop':sum(not r[field] and r['n_tp']==0 for r in sub)}
        outcome['result'][k]=summary
    print(json.dumps(outcome,indent=2),flush=True)
    with (ROOT/'crop.csv').open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,list(rows[0]));w.writeheader();w.writerows(rows)
    (ROOT/'crop_summary.json').write_text(json.dumps(outcome,indent=2),encoding='utf8')
if __name__=='__main__':compare()

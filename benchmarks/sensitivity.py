"""A separate, exploratory check of confidence sensitivity on the existing validation set."""
from paired import ROOT, csv, dataset_items, load_pt, model_files, non_max_suppression, np, torch
thresholds=[.25,.35,.40,.50,.60,.70,.80,.90,.95]

def score(pred,lab):
    match=False
    if lab is not None and len(pred):
        cl,gt=lab
        area=lambda a:np.prod(np.maximum(0.,a[...,2:4]-a[...,:2]),axis=-1)
        inter=np.prod(np.maximum(0.,np.minimum(pred[:,2:4],gt[2:])-np.maximum(pred[:,:2],gt[:2])),axis=-1)
        iou=inter/(area(pred)+area(gt)-inter+1e-12)
        match=bool(np.max(iou)>=.5)
    return int(match),len(pred)-int(match),int(lab is not None)-int(match),int(len(pred)==int(lab is not None))

@torch.inference_mode()
def examine():
    items,sha=dataset_items()
    results=[]
    all_preds=[]
    for k in ['team_n','team_s']:
        model,meta=load_pt(model_files[k])
        predictions=[]
        for fname,x,lab in items:
            out=non_max_suppression(model(x),conf_thres=.25,iou_thres=.7,agnostic=True)[0].numpy()
            predictions.append((out,lab))
            for x1,y1,x2,y2,conf,cl in out:
                all_preds.append({'id':fname,'model':k,'gt':str(lab[1].tolist()) if lab else '',
                    'x1':x1,'y1':y1,'x2':x2,'y2':y2,'conf':conf,'class':int(cl)})
        for threshold in thresholds:
            scores=[]
            for pred,lab in predictions:
                scores.append(score(pred[pred[:,4]>threshold],lab))
            tp,fp,fn,qty=map(int,np.sum(scores,axis=0))
            results.append({'model':k,'confidence':threshold,'tp':tp,'fp':fp,'fn':fn,'correct_qty':qty})
            print(results[-1],flush=True)
    for name,rows in [('sensitivity',results),('predictions',all_preds)]:
        with (ROOT/(name+'.csv')).open('w',newline='',encoding='utf8') as f:
            out=csv.DictWriter(f,list(rows[0]))
            out.writeheader()
            out.writerows(rows)
if __name__=='__main__':examine()

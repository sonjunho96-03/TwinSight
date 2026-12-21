"""카메라 노드 (라즈베리파이 5). 웹캠 화면을 CPU 로 추론하고, 결과를 MQTT 로 내보냅니다.

    python cam_node.py --name cam1
    python cam_node.py --name cam2 --source 0 --model yolov8n.pt --imgsz 320
    python cam_node.py --name cam1 --show          # VNC 화면에 창도 띄움

내보내는 것
    frame  : 상자를 그린 화면 (JPEG). 매번
    event  : 지켜보는 종류가 구역에 "들어옴(enter)" / "나감(leave)". 들어올 때는 원본 사진을 함께
    status : 5초마다. 속도, 온도, 지금의 설정
받는 것 (cmd)
    {"set": {"conf": 0.4}}                       기준값
    {"set": {"watch": ["person", "cup"]}}        지켜볼 종류
    {"set": {"zone": [0.3, 0.0, 1.0, 1.0]}}      감시 구역 (x1, y1, x2, y2, 0 ~ 1)
    {"model": "pets_best.pt"}                    모델 교체
"""
import argparse
import base64
import queue
from collections import Counter
import time
from pathlib import Path

import cv2
from ultralytics import YOLO

from common import connect, pack, topic, unpack

parser = argparse.ArgumentParser()
parser.add_argument("--name", default="cam1")
parser.add_argument("--source", default="0", help="웹캠 번호, 또는 영상 파일")
parser.add_argument("--model", default="yolov8n.pt")
parser.add_argument("--imgsz", type=int, default=320, help="추론 입력 크기. 작을수록 빠름")
parser.add_argument("--conf", type=float, default=0.5)
parser.add_argument("--watch", nargs="+", default=["person"])
parser.add_argument("--need", type=int, default=2, help="몇 번 연속 보여야 들어온 것으로 칠지")
parser.add_argument("--miss", type=int, default=5, help="몇 번 연속 안 보여야 나간 것으로 칠지")
parser.add_argument("--show", action="store_true")
args = parser.parse_args()

# ---------------------------------------------------------------- 설정 (명령으로 바뀔 수 있음)
state = {"conf": args.conf, "watch": list(args.watch), "zone": [0.0, 0.0, 1.0, 1.0], "model": args.model}
capture_requests = queue.Queue(maxsize=8)
pending_model = []                       # 명령으로 온 모델 이름. 추론 사이에 바꿔 끼웁니다


def on_message(t, payload):
    command = unpack(payload) or {}
    capture = command.get("capture")
    if isinstance(capture, str) and len(capture) == 32:
        try:
            capture_requests.put_nowait(capture)
        except queue.Full:
            pass
    for key, value in command.get("set", {}).items():
        if key in ("conf", "watch", "zone"):
            state[key] = value
            print(f"[명령] {key} = {value}")
    if "model" in command:
        pending_model.append(command["model"])


will = (topic(args.name, "status"), pack({"cam": args.name, "online": False}))
client = connect(args.name, on_message, [topic(args.name, "cmd"), topic("all", "cmd")], will)

model = YOLO(state["model"])
source = int(args.source) if args.source.isdigit() else args.source
camera = cv2.VideoCapture(source, cv2.CAP_V4L2) if isinstance(source, int) else cv2.VideoCapture(source)
camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
if not camera.isOpened():
    raise SystemExit(f"카메라를 열지 못했습니다: {args.source}  (v4l2-ctl --list-devices 로 번호 확인)")


def temperature():
    try:
        return round(int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000, 1)
    except (OSError, ValueError):
        return 0.0


def in_zone(box):
    """상자의 가운데가 감시 구역 안에 있는가"""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    x1, y1, x2, y2 = state["zone"]
    return x1 <= cx <= x2 and y1 <= cy <= y2


seen, gone, since = {}, {}, {}           # 종류별: 연속으로 본 횟수, 연속으로 못 본 횟수, 들어온 시각
present = set()                          # 지금 구역 안에 있다고 보고 있는 종류
count, frames, last_status, fps, infer_ms = 0, 0, 0.0, 0.0, 0.0
tick = time.time()
print(f"노드 {args.name}: 모델 {state['model']}, 지켜보는 종류 {state['watch']}  (끝내려면 Ctrl+C)")

try:
    while True:
        try:
            capture_id = capture_requests.get_nowait()
        except queue.Empty:
            capture_id = None
        if pending_model:
            name = pending_model.pop()
            try:
                model = YOLO(name)
                state["model"] = name
                print(f"[명령] 모델을 {name} 로 바꿨습니다. 종류: {list(model.names.values())[:8]}")
            except Exception as error:
                print(f"[명령] 모델 {name} 을 열지 못했습니다: {error}")

        ok, frame = camera.read()
        if not ok:
            if isinstance(source, str):                    # 영상 파일이면 처음으로 되감기
                camera.set(cv2.CAP_PROP_POS_FRAMES, 0)
                continue
            print("카메라에서 화면을 받지 못했습니다.")
            break
        clean = frame.copy()

        started = time.time()
        result = model.predict(frame, imgsz=args.imgsz, conf=state["conf"], verbose=False)[0]
        infer_ms = (time.time() - started) * 1000

        # ---- 찾은 것들을 정리: (종류 이름, 신뢰도, 0~1 좌표)
        found = []
        for box, conf, cls in zip(result.boxes.xyxyn.tolist(), result.boxes.conf.tolist(), result.boxes.cls.tolist()):
            found.append((model.names[int(cls)], float(conf), [round(v, 4) for v in box]))

        if capture_id:
            ok, snapshot = cv2.imencode(".jpg", clean)
            if ok:
                counts = Counter(label for label, _, box in found if in_zone(box))
                response = {"id": capture_id, "counts": dict(counts),
                            "image": base64.b64encode(snapshot.tobytes()).decode("ascii")}
                client.publish(topic(args.name, "capture"), pack(response), qos=1)

        # ---- 화면에 그리기: 구역(노랑), 지켜보는 종류(초록), 그 밖(회색)
        h, w = frame.shape[:2]
        zx1, zy1, zx2, zy2 = state["zone"]
        cv2.rectangle(frame, (int(zx1 * w), int(zy1 * h)), (int(zx2 * w) - 1, int(zy2 * h) - 1), (0, 215, 255), 1)
        for label, conf, box in found:
            hit = label in state["watch"] and in_zone(box)
            color = (60, 200, 60) if hit else (150, 150, 150)
            p1, p2 = (int(box[0] * w), int(box[1] * h)), (int(box[2] * w), int(box[3] * h))
            cv2.rectangle(frame, p1, p2, color, 2)
            cv2.putText(frame, f"{label} {conf:.2f}", (p1[0] + 2, max(14, p1[1] - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)
        cv2.putText(frame, f"{args.name} {time.strftime('%H:%M:%S')} {infer_ms:.0f}ms", (8, h - 10),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        ok, jpeg = cv2.imencode(".jpg", cv2.resize(frame, (480, 360)), [cv2.IMWRITE_JPEG_QUALITY, 60])
        client.publish(topic(args.name, "frame"), jpeg.tobytes(), qos=0)

        # ---- 여기부터가 사건의 규칙입니다. 과제에서 고치는 곳 ----
        now = time.time()
        for label in state["watch"]:
            hits = [(conf, box) for l, conf, box in found if l == label and in_zone(box)]
            if hits:
                seen[label] = seen.get(label, 0) + 1
                gone[label] = 0
            else:
                seen[label] = 0
                gone[label] = gone.get(label, 0) + 1

            if label not in present and seen[label] >= args.need:             # 들어옴
                present.add(label)
                since[label] = now
                count += 1
                conf, box = max(hits)
                ok, snap = cv2.imencode(".jpg", clean, [cv2.IMWRITE_JPEG_QUALITY, 85])
                event = {"id": f"{args.name}-{int(now)}-{count:04d}", "cam": args.name, "kind": "enter",
                         "label": label, "conf": round(conf, 3), "box": box, "count": len(hits),
                         "ts": round(now, 3), "infer_ms": round(infer_ms),
                         "image": base64.b64encode(snap.tobytes()).decode()}
                client.publish(topic(args.name, "event"), pack(event), qos=1)
                print(f"[{time.strftime('%H:%M:%S')}] 들어옴  {label} {conf:.2f}  ({event['id']})")
            elif label in present and gone[label] >= args.miss:               # 나감
                present.discard(label)
                count += 1
                event = {"id": f"{args.name}-{int(now)}-{count:04d}", "cam": args.name, "kind": "leave",
                         "label": label, "dwell": round(now - since[label], 1), "ts": round(now, 3)}
                client.publish(topic(args.name, "event"), pack(event), qos=1)
                print(f"[{time.strftime('%H:%M:%S')}] 나감    {label}  {event['dwell']}초 머무름")
        # ---- 여기까지 ----

        frames += 1
        if now - tick >= 2:
            fps, frames, tick = frames / (now - tick), 0, now
        if now - last_status >= 5:
            last_status = now
            status = dict(state, cam=args.name, online=True, fps=round(fps, 1), infer_ms=round(infer_ms),
                          temp=temperature(), present=sorted(present), ts=round(now, 3))
            client.publish(topic(args.name, "status"), pack(status), qos=1, retain=True)

        if args.show:
            cv2.imshow(args.name, frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
except KeyboardInterrupt:
    pass
finally:
    client.publish(topic(args.name, "status"), pack({"cam": args.name, "online": False}), qos=1, retain=True)
    time.sleep(0.3)
    camera.release()
    cv2.destroyAllWindows()

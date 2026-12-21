"""Equipment rental dashboard and SQLite transaction service."""
import base64
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import queue
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
ASSETS = {
    "/": ("dashboard.html", "text/html; charset=utf-8"),
    "/dashboard.css": ("dashboard.css", "text/css; charset=utf-8"),
    "/dashboard.js": ("dashboard.js", "text/javascript; charset=utf-8"),
}
CAMERAS = ("cam1", "cam2")
CAMERA_NAMES = {"cam1": "카메라 1", "cam2": "카메라 2"}
FRAME_FRESH = 5       # 최근 이 초 안에 영상이 온 카메라만 연결된 것으로 봄
VERIFY_WAIT = 20      # AI-G 가 다른 검증 중이면 이 초까지 기다림

class Service:
    def __init__(self, db_path, preview, verifier=None):
        self.db_path = db_path
        self.preview = preview
        self.verifier = verifier
        self.mqtt = None
        self.topic = None
        self.lock = threading.Lock()
        self.verify_lock = threading.Lock()
        self.frames = {}
        self.requests = {}
        self.tokens = {}

    def connect(self):
        db = sqlite3.connect(self.db_path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def on_message(self, topic_name, payload):
        _, camera, kind = topic_name.split("/")
        if camera not in CAMERAS:
            return
        if kind == "frame" and payload.startswith(b"\xff\xd8") and len(payload) <= 2_000_000:
            with self.lock:
                self.frames[camera] = (time.monotonic(), payload)
        elif kind == "capture" and len(payload) <= 4_000_000:
            try:
                result = json.loads(payload)
                key = result["id"]
                if not isinstance(key, str):
                    return
            except (ValueError, TypeError, KeyError):
                return
            with self.lock:
                pending = self.requests.get(key)
                if pending:
                    try:
                        pending.put_nowait(result)
                    except queue.Full:
                        pass

    def camera_online(self, camera):
        with self.lock:
            frame = self.frames.get(camera)
        return bool(frame) and time.monotonic() - frame[0] < FRAME_FRESH

    def capture_all(self):
        """연결된 카메라 모두에 촬영을 동시에 요청하고 {카메라: (1차 결과, 사진)} 과 꺼진 카메라 목록을 돌려줍니다."""
        if self.mqtt is None or not self.mqtt.is_connected():
            raise ValueError("MQTT 브로커 연결을 확인하세요.")
        online = [camera for camera in CAMERAS if self.camera_online(camera)]
        offline = [camera for camera in CAMERAS if camera not in online]
        if not online:
            raise ValueError("연결된 카메라가 없습니다. 카메라 영상을 확인하세요.")
        waiting = {camera: (secrets.token_hex(16), queue.Queue(maxsize=1)) for camera in online}
        with self.lock:
            for key, pending in waiting.values():
                self.requests[key] = pending
        shots = {}
        try:
            for camera, (key, _) in waiting.items():
                self.mqtt.publish(self.topic(camera, "cmd"), json.dumps({"capture": key}), qos=0)
            deadline = time.monotonic() + 10
            for camera, (key, pending) in waiting.items():
                name = CAMERA_NAMES[camera]
                try:
                    result = pending.get(timeout=max(0.1, deadline - time.monotonic()))
                except queue.Empty:
                    raise ValueError(f"{name} 촬영 응답이 없습니다.") from None
                image = base64.b64decode(result["image"], validate=True)
                if not image.startswith(b"\xff\xd8") or len(image) > 2_000_000:
                    raise ValueError(f"{name}의 촬영 이미지가 올바르지 않습니다.")
                shots[camera] = (counts(result["counts"]), image)
        finally:
            with self.lock:
                for key, _ in waiting.values():
                    self.requests.pop(key, None)
        return shots, offline

    def second_pass(self, image):
        # 다른 검증이 끝날 때까지 기다림 (NPU 는 한 번에 한 장만 처리)
        if not self.verify_lock.acquire(timeout=VERIFY_WAIT):
            raise ValueError("AI-G 검증이 밀려 있습니다. 잠시 후 다시 체크하세요.")
        try:
            with tempfile.TemporaryDirectory(prefix="topst-capture-") as temp:
                path = Path(temp) / "capture.jpg"
                path.write_bytes(image)
                try:
                    result = subprocess.run([sys.executable, str(self.verifier), str(path)],
                                            capture_output=True, timeout=30, check=True)
                except (subprocess.SubprocessError, OSError):
                    raise ValueError("AI-G 검증 실행에 실패했습니다.") from None
                try:
                    return counts(json.loads(result.stdout))
                except (ValueError, TypeError):
                    raise ValueError("AI-G 검증 결과 형식을 확인하세요.") from None
        finally:
            self.verify_lock.release()

    def check(self, body):
        user, action = body["user"], body["action"]
        with closing(self.connect()) as db:
            validate_user(db, user, action)
            catalog = {r["label"]: r for r in records(db, "SELECT * FROM equipment")}
        # 카메라마다 (1차 결과, 2차 결과 또는 None). 부품이 놓인 카메라만 cam1 -> cam2 순서로 검증합니다.
        offline = []
        if self.preview:
            cameras = {"cam1": (counts(body.get("first")), counts(body.get("second")))}
        else:
            shots, offline = self.capture_all()
            cameras = {camera: (first, None) for camera, (first, _) in shots.items()}
            loaded = [camera for camera in CAMERAS if camera in cameras and sum(cameras[camera][0].values())]
            # 어느 카메라든 2개 이상이면 검증할 필요 없이 바로 안내
            if self.verifier and loaded and all(sum(cameras[c][0].values()) == 1 for c in loaded):
                for camera in loaded:
                    cameras[camera] = (cameras[camera][0], self.second_pass(shots[camera][1]))
        loaded = [camera for camera in CAMERAS if camera in cameras and sum(cameras[camera][0].values())]
        verified = [camera for camera in loaded if cameras[camera][1] is not None]
        prefix = (lambda camera: "") if self.preview else (lambda camera: CAMERA_NAMES[camera] + " · ")
        result = {
            "first": [{"name": prefix(camera) + row["name"], "quantity": row["quantity"]}
                      for camera in loaded for row in describe(cameras[camera][0], catalog)],
            "second": None if not verified else [
                {"name": prefix(camera) + "검출 개수", "quantity": sum(cameras[camera][1].values())}
                for camera in verified
            ],
            "token": None,
        }
        note = "" if not offline else " (" + ", ".join(CAMERA_NAMES[c] for c in offline) + " 연결 안 됨)"
        crowded = [camera for camera in loaded if sum(cameras[camera][0].values()) != 1]
        failed = [camera for camera in verified if sum(cameras[camera][1].values()) != 1]
        labels = [next(iter(cameras[camera][0])) for camera in loaded]
        if not loaded:
            result["message"] = "카메라 1이나 2에 장비를 한 개 올려 주세요." + note
        elif crowded:
            result["message"] = ", ".join(CAMERA_NAMES[c] for c in crowded) + "에는 장비를 한 개만 올려 주세요." + note
        elif len(verified) != len(loaded):
            result["message"] = "1차 인식 완료. AI-G 2차 검증을 연결하면 대여·반납을 확정할 수 있습니다." + note
        elif failed:
            result["message"] = (", ".join(CAMERA_NAMES[c] for c in failed)
                                 + ": AI-G에서 정확히 1개가 검출되어야 합니다. 장비 위치를 확인하고 다시 체크하세요." + note)
        elif any(label not in catalog for label in labels):
            result["message"] = "장비 목록에 등록되지 않은 인식 품목이 있습니다." + note
        else:
            items = {}
            for label in labels:                       # 두 카메라에 같은 장비면 수량 2
                item_id = catalog[label]["id"]
                items[item_id] = items.get(item_id, 0) + 1
            with closing(self.connect()) as db:
                try:
                    validate_stock(db, user, action, items)
                except ValueError as error:
                    result["message"] = str(error) + note
                    return result
            token = secrets.token_urlsafe(24)
            now = time.monotonic()
            with self.lock:
                self.tokens = {key: value for key, value in self.tokens.items() if value[0] > now}
                self.tokens[token] = (now + 120, user, action, items)
            result.update(token=token, message=f"검증 완료 ({len(labels)}개). 품목과 수량을 확인한 뒤 확정하세요." + note)
        return result

def records(db, sql, args=()):
    return [dict(row) for row in db.execute(sql, args)]

def counts(items):
    if not isinstance(items, dict) or len(items) > 100:
        raise ValueError("품목별 인식 결과 형식을 확인하세요.")
    for label, quantity in items.items():
        if not isinstance(label, str) or not label.strip() or len(label) > 100 or type(quantity) is not int or not 1 <= quantity <= 10000:
            raise ValueError("품목명과 수량을 확인하세요.")
    return items

def describe(items, catalog):
    return [{"name": catalog[label]["name"] if label in catalog else label, "quantity": quantity}
            for label, quantity in sorted(items.items())]

def validate_user(db, user, action):
    if type(user) is not int or action not in ("rent", "return") or not db.execute(
        "SELECT 1 FROM users WHERE id=?", (user,)
    ).fetchone():
        raise ValueError("사용자와 작업을 선택하세요.")

def validate_stock(db, user, action, items):
    for item_id, quantity in items.items():
        equipment = db.execute("SELECT name, total FROM equipment WHERE id=?", (item_id,)).fetchone()
        if not equipment:
            raise ValueError("장비 목록을 다시 확인하세요.")
        if action == "rent":
            condition, args = "equipment_id=?", (item_id,)
        else:
            condition, args = "equipment_id=? AND user_id=?", (item_id, user)
        loaned = db.execute("""
            SELECT COALESCE(SUM(CASE action WHEN 'rent' THEN quantity ELSE -quantity END),0)
            FROM rentals WHERE """ + condition, args).fetchone()[0]
        limit = equipment["total"] - loaned if action == "rent" else loaned
        if quantity > limit:
            reason = "대여 가능 재고" if action == "rent" else "본인 미반납 수량"
            raise ValueError(f'{equipment["name"]}: {reason}를 초과했습니다.')

class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def reply(self, data, status=200):
        self.send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        service = self.server.service
        try:
            if self.path in ASSETS:
                name, kind = ASSETS[self.path]
                self.send(200, (HERE / name).read_bytes(), kind)
            elif self.path in ("/camera/cam1", "/camera/cam2"):
                camera = self.path.rsplit("/", 1)[1]
                with service.lock:
                    frame = service.frames.get(camera)
                if frame and time.monotonic() - frame[0] < 5:
                    self.send(200, frame[1], "image/jpeg")
                else:
                    self.reply({"error": "카메라 연결 대기"}, 404)
            else:
                self.reply({"error": "경로를 찾을 수 없습니다."}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass

if __name__ == "__main__":
    raise SystemExit("대시보드는 v3.py를 사용하세요. PC 실습은 python v3.py --demo")

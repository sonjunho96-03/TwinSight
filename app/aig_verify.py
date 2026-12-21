"""Run the AI-G single-class model on one image and report the number detected."""
import json
import math
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
HEADER = re.compile(r"\b(\d+)\s+objects?\s+(?:is|are)\s+detected\b", re.IGNORECASE)
BOX = re.compile(r"\bx1\s+y1\s+x2\s+y2\s*=.*?\bclass:\s*\d+\b.*?\bscore:\s*[\d.]+", re.IGNORECASE)
SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=4"]
POLL_LIMIT = 6   # 결과가 나오길 기다리는 최대 초

def parse_count(log):
    reports = list(HEADER.finditer(log))
    if not reports:
        raise ValueError("AI-G 로그에 검출 개수 보고가 없습니다.")
    report = reports[-1]
    count = int(report[1])
    if len(BOX.findall(log[report.end():])) != count:
        raise ValueError("AI-G 로그의 검출 개수와 검출 행 수가 다릅니다.")
    return count

def prepare_image(source, output):
    import cv2
    import numpy as np

    image = cv2.imread(str(source))
    if image is None:
        raise ValueError("촬영 이미지를 읽을 수 없습니다.")
    height, width = image.shape[:2]
    scale = min(1280 / width, 720 / height)
    new_width = max(1, round(width * scale))
    new_height = max(1, round(height * scale))
    x, y = (1280 - new_width) // 2, (720 - new_height) // 2
    canvas = np.full((720, 1280, 3), 114, dtype=np.uint8)
    canvas[y:y + new_height, x:x + new_width] = cv2.resize(image, (new_width, new_height))
    if not cv2.imwrite(str(output), canvas):
        raise ValueError("AI-G 입력 이미지를 저장할 수 없습니다.")

def verify(source, config):
    host = config["aig"]
    model = config["aig_model"]
    wait = float(config.get("aig_wait", 1))
    if not re.fullmatch(r"[\w.-]+@[\w.-]+", host):
        raise ValueError("AI-G SSH 주소는 사용자@주소 형식으로 입력하세요.")
    if not math.isfinite(wait) or not 0.1 <= wait <= 6:
        raise ValueError("aig_wait에는 0.1~6초를 입력하세요.")
    remote_dir = "/tmp/topst-rental-" + secrets.token_hex(12)
    remote_in = remote_dir + "/input.png"
    remote_out = remote_dir + "/output.png"
    ssh = ["ssh", *SSH_OPTIONS, host]
    with tempfile.TemporaryDirectory(prefix="topst-aig-") as folder:
        local = Path(folder) / "input.png"
        prepare_image(source, local)
        subprocess.run([*ssh, "umask 077; mkdir " + remote_dir], check=True, timeout=5)
        try:
            subprocess.run(["scp", "-q", *SSH_OPTIONS, str(local), host + ":" + remote_in],
                           check=True, timeout=6)
            inference = shlex.join(["stdbuf", "-oL", "-eL", "tcnnapp",
                                    "-i", "file", "-p", remote_in, "-o", "file",
                                    "-P", remote_out, "-n", model])
            remote_log = remote_dir + "/run.log"
            # [수정 2026-12-16] tcnnapp 은 파일 모드에서 결과를 0.3~0.6초 만에 쓰고, 그 뒤로는 꺼지지 않고 멈춰 있습니다.
            # 예전에는 무조건 aig_wait(1초) 뒤 INT, 그래도 안 꺼지면 2초 뒤 KILL 이라 매번 약 3초를 버렸습니다.
            # 이제 0.1초마다 보다가 결과 사진과 '... is detected' 줄이 생기면 바로 끕니다 (최대 POLL_LIMIT 초).
            # 상자 줄이 다 찍히도록 0.2초 여유를 둡니다. parse_count 가 개수와 상자 줄 수를 다시 맞춰 봅니다.
            ticks = int(POLL_LIMIT * 10)
            command = (f"{inference} </dev/null >{remote_log} 2>&1 & P=$!; i=0; "
                       f"while [ $i -lt {ticks} ] && kill -0 $P 2>/dev/null; do "
                       f"test -s {remote_out} && grep -q 'is detected' {remote_log} && break; "
                       f"sleep 0.1; i=$((i+1)); done; "
                       f"sleep 0.2; kill -INT $P 2>/dev/null; sleep 0.3; kill -9 $P 2>/dev/null; wait $P 2>/dev/null; "
                       f"cat {remote_log}; test -s {remote_out}")
            result = subprocess.run([*ssh, command], check=True, capture_output=True,
                                    text=True, errors="replace", timeout=12)
            return parse_count(result.stdout)
        finally:
            try:
                subprocess.run([*ssh, "rm -rf -- " + remote_dir], timeout=4,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, subprocess.TimeoutExpired):
                pass

def main():
    try:
        config = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
        quantity = verify(Path(sys.argv[1]), config)
        print(json.dumps({"detected": quantity} if quantity else {}))
    except (ValueError, KeyError, IndexError, OSError, subprocess.SubprocessError) as error:
        print(f"AI-G: {error}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())

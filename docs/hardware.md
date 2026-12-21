# TwinSight 실습 환경 구성

[README](../README.md) · [구현과 문제 해결](engineering.md) · [검증 결과](validation.md)

실물 장비를 연결하려면 팀의 모델 파일, 보드별 실행 환경과 통신 가능한 사설망이 필요합니다. 웹과 DB만 확인하려면 `app` 폴더에서 `python v3.py --demo`를 실행하세요. 아래의 보드 설정은 건너뛰어도 됩니다.

<a id="admin"></a>
## 관리자 로그인 설정

기본 상태에서는 관리자 로그인이 꺼져 있습니다. 관리자 화면을 확인하려면 서버를 시작하는 프로세스에만 `TWINSIGHT_ADMIN_PASSWORD`를 지정하세요. 서버가 실행 중이라면 종료한 뒤 다시 시작합니다. 로그인 이름은 `twinsight`입니다. 관리자에게는 현황과 전체 이력 조회 권한만 있습니다.

PC에서 다음 명령을 `app` 폴더에서 실행하면 비밀번호를 화면이나 명령 기록에 남기지 않고 데모를 열 수 있습니다. 입력할 때 글자가 보이지 않습니다.

```sh
python -c "import getpass,os,v3,sys; os.environ['TWINSIGHT_ADMIN_PASSWORD']=getpass.getpass('Admin password: '); sys.argv=['v3.py','--demo']; v3.main()"
```

다른 서비스에서 쓰는 비밀번호는 피하세요. 실제 운영 환경의 관리자 값, 계정 명단, DB 파일은 저장소에 포함하지 않습니다. 공개 인터넷에 노출할 용도로 설계한 서버가 아닙니다.

## 1. 장치와 모델 준비

| 장치 | 실행할 것 | 필요한 자원 |
| --- | --- | --- |
| Raspberry Pi 5 두 대 | 각각 `cam_node.py` | 각 Pi에 USB 카메라 한 대와 팀의 `parts_v2.pt` |
| TOPST D3-G | MQTT 브로커, `v3.py`, `aig_verify.py` | SQLite, Python, SSH 및 SCP 클라이언트 |
| TOPST AI-G | 보드 SDK의 `tcnnapp` | NPU에 맞춰 컴파일한 `part_s_v2_quantized/`와 SSH 서버 |

- **Pi 모델**은 YOLOv8n으로 [장비 10종](../app/equipment.json)을 구분합니다. 모델의 클래스 이름과 장비 목록의 `label`이 같아야 합니다. 일반 COCO 가중치로는 이 실습 품목을 구분할 수 없습니다.
- **AI-G 모델**은 YOLOv8s에서 장비들을 한 종류로 학습했습니다. 팀은 ONNX 모델을 TC-NN Toolkit에서 변환·양자화·컴파일하고 보드용 네트워크 객체를 빌드했습니다. 보드 SDK와 호환되는 `net.so`, `npu_cmd.bin`, `quantized_network.bin` 등을 같은 모델 디렉터리에 준비합니다.
- 도구와 모델은 별도 관리합니다. [TOPST NPU Toolkit](https://github.com/topst-development/Documentation/blob/main/Single%20Board%20Computer/G%20Model/AI-G/Software/2.%20TOPST%20AI-G%20NPU%20toolkit.md)과 [TCNNAPP](https://github.com/topst-development/Documentation/blob/main/Single%20Board%20Computer/G%20Model/AI-G/Software/4.%20TCNNAPP.md)에서 보드 버전에 맞는 빌드와 실행 예시를 확인하세요.

## 2. 통신 설정

각 장치의 `app` 폴더에서 [예시 설정](../app/config.example.json)을 `config.json`으로 복사하세요. 설정 파일이 이미 있으면 덮어쓰지 않습니다.

```bash
cp -n config.example.json config.json
```

| 항목 | 입력할 값 |
| --- | --- |
| `team` | D3-G와 두 Pi가 공유하는 MQTT 토픽 접두어. 슬래시와 와일드카드 없이 지정 |
| `broker` | 각 장치에서 접근할 수 있는 MQTT 브로커 호스트. 기본 통신 포트 1883 |
| `aig` | D3-G에서 사용할 AI-G SSH 접속 대상. `사용자@호스트` 형식 |
| `aig_model` | AI-G 안에서 `tcnnapp`이 읽을 모델 폴더의 절대 경로 |

Pi에서는 `team`과 `broker`만 필요합니다. D3-G에서는 네 항목을 모두 지정하세요. 예시의 `.invalid` 주소는 실제 장치를 가리키지 않습니다.

- 팀이 통제하는 실습망에서만 HTTP와 MQTT를 사용합니다. 브로커는 장치별로 필요한 토픽 접근만 허용하세요. 이 예제의 MQTT 클라이언트는 평문 TCP를 사용합니다.
- D3-G에서 AI-G의 SSH 호스트 키를 확인하고, 장치 운영자가 승인한 키로 비대화식 접속을 설정합니다. `aig_verify.py`는 `BatchMode=yes`를 사용합니다. 개인 키나 비밀번호를 설정 JSON에 넣지 않습니다.
- AI-G에서 `tcnnapp`과 `stdbuf`를 실행할 수 있어야 합니다. 카메라 또는 모델이 준비되지 않았다면 PC 데모로 먼저 검수 절차를 확인하세요.

## 3. D3-G에서 서버 시작

보드 이미지에 포함된 패키지를 먼저 확인하세요. Python 3.10 이상과 SQLite를 사용하며, OpenCV·NumPy·Paho MQTT가 필요합니다. 보드에서 pip와 호환되는 패키지를 사용할 수 있을 때는 가상 환경에서 다음과 같이 설치할 수 있습니다.

```bash
cd TwinSight/app
python3 -m pip install -r requirements-d3.txt
python3 v3.py --init-db
python3 v3.py
```

`--init-db`는 최초 1회만 실행합니다. 초기 장비 10종을 넣고 회원과 거래를 비워 둡니다. 이미 `twinsight.sqlite3`가 있으면 덮어쓰지 않고 종료합니다. PC 모의 검수용 `demo.sqlite3`와 분리되어 있습니다.

기본 접속 주소는 `http://127.0.0.1:8082/`입니다. 다른 PC에서 접속하려면 서버 시작 명령을 `python3 v3.py --lan <D3-G의 사설 IPv4>`로 바꾸고 해당 주소의 8082 포트를 엽니다. LAN 설정은 데모와 동시에 쓸 수 없습니다.

## 4. 각 Pi에서 카메라 시작

두 Pi에서 각각 `app` 폴더로 이동합니다. 장비용 모델의 경로를 실제 파일 위치에 맞추고 본인 장치에 해당하는 명령 하나만 실행합니다.

```bash
python3 -m pip install -r requirements-pi.txt

# 첫 번째 Pi
python3 cam_node.py --name cam1 --source 0 --model /opt/twinsight/models/parts_v2.pt --imgsz 640

# 두 번째 Pi
python3 cam_node.py --name cam2 --source 0 --model /opt/twinsight/models/parts_v2.pt --imgsz 640
```

카메라 번호는 각 Pi의 로컬 장치 번호입니다. 두 Pi 모두 첫 번째 카메라를 쓰면 둘 다 `--source 0`입니다. `cam1`과 `cam2`가 MQTT에서 두 장치를 구분합니다.

## 5. 연결 점검

1. 각 장치의 MQTT 연결 메시지를 확인하고 웹에서 두 미리보기가 갱신되는지 봅니다.
2. 한쪽에만 장비를 올려 한 개가 표시되는지 확인합니다. 이어 두 곳에 하나씩 올려 한 사람의 목록에 두 개가 추가되는지 봅니다.
3. 검수 완료 시점에는 재고가 유지되는지, 확정 뒤에는 재고와 내 장비가 함께 변하는지 확인합니다.
4. 같은 장비를 반납하고 미반납 수량과 이력을 확인합니다. 테스트에는 별도의 검증용 DB와 가상 회원을 사용하세요.

카메라로 찍은 원본과 결과물은 검증용 임시 경로에서 처리합니다. 연결 장애가 있으면 장치의 임시 파일이 남을 수 있습니다. 실제 운영 기록과 모델, 개인 키, 실습망 설정을 Git에 추가하지 마세요.

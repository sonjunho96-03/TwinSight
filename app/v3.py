"""TwinSight dashboard. Use --demo locally, or --init-db once before hardware setup."""
import hashlib
import ipaddress
import os
import re
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone, timedelta, date
from http.cookies import SimpleCookie
from contextlib import closing
from pathlib import Path
import json
import secrets
import sqlite3
import threading
import time
from hub import (Service, Handler, ThreadingHTTPServer, HERE, CAMERAS,
                 ASSETS, records, validate_stock)

AFFILIATIONS = ('온디바이스 AI SW개발1기', '온디바이스 AI SW개발2기')
ADMIN_NAME = 'twinsight'
ADMIN_ID = 0  # Session principal only. Registered users have positive SQLite IDs.
ASSETS.update({
    '/equipment.js': ('equipment.js', 'application/javascript; charset=utf-8'),
    '/team.png': ('team.png', 'image/png'),
    '/pi-symbol.png': ('pi-symbol.png', 'image/png'),
    '/lab.png': ('lab.png', 'image/png'),
})

def today():
    return datetime.now(timezone(timedelta(hours=9))).date()

def digest(password, salt):
    return hashlib.pbkdf2_hmac("sha256",password.encode(),salt,600000)

def login_name(name):
    if not isinstance(name,str) or not re.fullmatch('[가-힣a-zA-Z0-9 ]{1,16}',name.strip()):
        raise ValueError('이름은 한글, 영문, 숫자로 16자 이내로 입력하세요.')
    return name.strip()

def check_affiliation(affiliation):
    if affiliation not in AFFILIATIONS:
        raise ValueError('소속을 선택하세요.')

def member_name(name):
    name=login_name(name)
    if name.lower()==ADMIN_NAME:
        raise ValueError('관리자 전용 이름입니다. 다른 이름을 입력하세요.')
    return name

def check_password(password):
    if not isinstance(password,str) or len(password)<4:
        raise ValueError('비밀번호를 4자 이상 입력하세요.')

def create_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY, name TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS equipment(
        id INTEGER PRIMARY KEY, label TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL, total INTEGER NOT NULL CHECK(total>=0))""")
    db.execute("""CREATE TABLE IF NOT EXISTS rentals(
        id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
        equipment_id INTEGER NOT NULL REFERENCES equipment(id),
        action TEXT NOT NULL CHECK(action IN ('rent','return')),
        quantity INTEGER NOT NULL CHECK(quantity>0),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, due TEXT)""")
def setup_preview(db,catalog):
    create_schema(db)
    if catalog.is_file():
        items=json.loads(catalog.read_text(encoding='utf-8'))
        db.execute("""DELETE FROM equipment WHERE label IN ('sample','sample_2')
            AND id NOT IN (SELECT equipment_id FROM rentals)""")
    elif not db.execute('SELECT 1 FROM equipment LIMIT 1').fetchone():
        items=[dict(label='sample',name='예시 장비',total=3),
               dict(label='sample_2',name='예시 장비 2',total=3)]
    else:
        return
    db.executemany("""INSERT INTO equipment(label,name,total)
        VALUES(:label,:name,:total) ON CONFLICT(label) DO UPDATE SET
        name=excluded.name,total=excluded.total""",items)

def init_database(path):
    """Seed the initial stock exactly once. Never open an existing file for writing."""
    items=json.loads(path.with_name('equipment.json').read_text(encoding='utf-8'))
    if not isinstance(items,list) or not items:
        raise ValueError('equipment.json에 장비를 등록하세요.')
    labels=set()
    for item in items:
        if (not isinstance(item,dict)
                or not isinstance(item.get('label'),str) or not item['label'].strip()
                or item['label'] in labels
                or not isinstance(item.get('name'),str) or not item['name'].strip()
                or type(item.get('total')) is not int or item['total']<0):
            raise ValueError('equipment.json의 장비 이름, 중복 라벨, 수량을 확인하세요.')
        labels.add(item['label'])
    os.close(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE')
        create_schema(db)
        setup_accounts(db)
        db.execute('CREATE INDEX my_rentals ON rentals(user_id,id)')
        db.executemany('INSERT INTO equipment(label,name,total) VALUES(:label,:name,:total)',items)

def setup_accounts(db):
    """Migrate inside the transaction opened by setup. Keep every user's original ID."""
    columns={r[1] for r in db.execute('PRAGMA table_info(accounts)')}
    legacy='number' in columns
    if legacy:
        db.execute('ALTER TABLE accounts RENAME TO legacy_accounts')
    db.execute("""CREATE TABLE IF NOT EXISTS accounts(
        user_id INTEGER PRIMARY KEY REFERENCES users(id),
        login_name TEXT NOT NULL COLLATE NOCASE,
        affiliation TEXT CHECK(affiliation IN ('온디바이스 AI SW개발1기','온디바이스 AI SW개발2기')),
        salt BLOB NOT NULL, hash BLOB NOT NULL)""")
    if legacy:
        # Do not assign a cohort to people who have never chosen one.
        try:
            for uid,name,salt,key in db.execute("""
                    SELECT a.user_id,u.name,a.salt,a.hash
                    FROM legacy_accounts a LEFT JOIN users u ON u.id=a.user_id"""):
                db.execute('INSERT INTO accounts(user_id,login_name,salt,hash) VALUES(?,?,?,?)',
                           (uid,login_name(name),salt,key))
        except (ValueError,sqlite3.IntegrityError) as error:
            raise RuntimeError('기존 계정의 명단 정보를 확인하세요.') from error
        db.execute('DROP TABLE legacy_accounts')
    # Some old accounts share names. Keep those IDs separate but prevent new collisions.
    db.execute('CREATE INDEX IF NOT EXISTS by_login_name ON accounts(login_name)')
    db.execute("""CREATE TRIGGER IF NOT EXISTS unique_join_name BEFORE INSERT ON accounts
        WHEN EXISTS (SELECT 1 FROM accounts WHERE login_name=NEW.login_name)
        BEGIN SELECT RAISE(ABORT,'duplicate login name'); END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS unique_rename BEFORE UPDATE OF login_name ON accounts
        WHEN EXISTS (SELECT 1 FROM accounts WHERE login_name=NEW.login_name AND user_id!=OLD.user_id)
        BEGIN SELECT RAISE(ABORT,'duplicate login name'); END""")

class Twin(Service):
    def setup(self, *, admin_password=None):
        self.admin_hash = None
        if admin_password:
            check_password(admin_password)
            self.admin_salt = secrets.token_bytes(16)
            self.admin_hash = digest(admin_password,self.admin_salt)
        self.sessions = {}
        self.attempts = defaultdict(deque)
        self.scan = threading.Lock()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self.preview:
                setup_preview(db,Path(self.db_path).parent/'equipment.json')
            if 'due' not in {r[1] for r in db.execute('pragma table_info(rentals)')}:
                db.execute("ALTER TABLE rentals ADD COLUMN due TEXT")
            setup_accounts(db)
            db.execute("CREATE INDEX IF NOT EXISTS my_rentals ON rentals(user_id,id)")

    def auth(self,b,join):
        name=(member_name if join else login_name)(b.get('name'))
        p=b.get('password')
        check_password(p)
        if join:
            check_affiliation(b.get('affiliation'))
        with self.lock:
            q=self.attempts[name.lower()]
            now=time.monotonic()
            while q and q[0]<now-60:
                q.popleft()
            if len(q)>=6:
                raise ValueError('잠시 후 다시 시도하세요.')
            q.append(now)
        with closing(self.connect()) as db, db:
            if name.lower()==ADMIN_NAME:
                if self.admin_hash is None or not secrets.compare_digest(self.admin_hash,digest(p,self.admin_salt)):
                    raise ValueError('이름 또는 비밀번호를 확인하세요.')
                uid=ADMIN_ID
            elif join:
                salt=secrets.token_bytes(16)
                key=digest(p,salt)
                uid=db.execute("INSERT INTO users(name) VALUES(?)",(name,)).lastrowid
                try:
                    db.execute('''INSERT INTO accounts(user_id,login_name,affiliation,salt,hash)
                                  VALUES(?,?,?,?,?)''',(uid,name,b['affiliation'],salt,key))
                except sqlite3.IntegrityError:
                    raise ValueError('이미 가입한 이름입니다. 다른 이름을 사용하거나 로그인하세요.') from None
            else:
                rows=db.execute('SELECT * FROM accounts WHERE login_name=?',(name,)).fetchall()
                if not rows:
                    digest(p,bytes(16))
                matches=[row['user_id'] for row in rows
                         if secrets.compare_digest(row['hash'],digest(p,row['salt']))]
                if not matches or ADMIN_ID in matches:
                    raise ValueError('이름 또는 비밀번호를 확인하세요.')
                if len(matches)>1:
                    raise ValueError('동명이인 계정을 구분할 수 없습니다. 관리자에게 이름 변경을 요청하세요.')
                uid=matches[0]
        sid=secrets.token_urlsafe(32)
        with self.lock:
            self.attempts.pop(name.lower(),None)
            self.sessions[sid]=(uid,time.monotonic()+1800)
        return sid

    def personal(self,uid):
        admin=uid==ADMIN_ID
        with closing(self.connect()) as db:
            db.execute('BEGIN')
            if admin:
                name,affiliation=ADMIN_NAME,''
                history=records(db,"""SELECT r.user_id,u.name,COALESCE(a.affiliation,'') affiliation,
                    r.equipment_id,r.action,r.quantity,r.due,datetime(r.created_at,'+9 hours') stamp
                    FROM rentals r JOIN users u ON u.id=r.user_id
                    LEFT JOIN accounts a ON a.user_id=r.user_id ORDER BY r.id""")
            else:
                name,affiliation=db.execute("""SELECT u.name,COALESCE(a.affiliation,'') FROM users u
                    LEFT JOIN accounts a ON a.user_id=u.id WHERE u.id=?""",(uid,)).fetchone()
                history=records(db,"""SELECT equipment_id,action,quantity,due,
                    datetime(created_at,'+9 hours') stamp FROM rentals WHERE user_id=? ORDER BY id""",(uid,))
            eq=records(db,"""SELECT e.*,total-COALESCE(SUM(CASE action WHEN 'rent'
                THEN quantity ELSE -quantity END),0) available FROM equipment e
                LEFT JOIN rentals r ON r.equipment_id=e.id GROUP BY e.id ORDER BY e.id""")
        # Keep each borrower's FIFO independent even when several people use the same item.
        loans=defaultdict(deque)
        for r in history:
            q=loans[(r.get('user_id',uid),r['equipment_id'])]
            if r['action']=='rent':
                r.update(outstanding=r['quantity'],returned_at=None,late_returned=0)
                q.append(r)
            else:
                count=r['quantity']
                while q and count:
                    loan=q[0]
                    used=min(count,loan['outstanding'])
                    count-=used
                    loan['outstanding']-=used
                    loan['returned_at']=r['stamp']
                    if loan['due'] and r['stamp'][:10]>loan['due']:
                        loan['late_returned']+=used
                    if not loan['outstanding']:
                        q.popleft()
        current=today()
        active=[]
        for q in loans.values():
            for r in q:
                days=max(0,(current-date.fromisoformat(r['due'])).days) if r['due'] else 0
                active.append(dict(r,quantity=r['outstanding'],overdue=days>0,days_overdue=days))
        return dict(uid=uid,admin=admin,name=name,affiliation=affiliation,equipment=eq,history=history[::-1],
                    loans=sorted(active,key=lambda r:r['due'] or '9999'),
                    preview=self.preview)

    def verify(self,uid,sid,b):
        if not self.scan.acquire(False):
            raise ValueError('다른 검수가 진행 중입니다. 잠시 후 다시 시도하세요.')
        try:
            action=b['action']
            # Preview synthesizes two camera inputs. Live never accepts client detections.
            if self.preview:
                first=Counter(x for x in b['samples'] if x)
                if len(b['samples'])!=2 or not first:
                    raise ValueError('예시 장비를 선택하세요.')
                b=dict(first=dict(first),second=dict(first))
                # Use the real two-camera branch on a temporary service.
                mock=Service(self.db_path,False,True)
                mock.capture_all=lambda: ({cam:({x:1},x) for cam,x in zip(CAMERAS,first.elements())},[])
                mock.second_pass=lambda x:{x:1}
                result=mock.check(dict(user=uid,action=action))
                if result['token']:
                    with self.lock:
                        self.tokens.update(mock.tokens)
            else:
                result=self.check(dict(user=uid,action=action))
            if result['token']:
                with self.lock:
                    now=time.monotonic()
                    self.tokens={k:v for k,v in self.tokens.items() if v[0]>now}
                    key=result['token']
                    _,_,_,items=self.tokens[key]
                    self.tokens[key]=(now+600,uid,action,items,sid)
                    result.update(items=items,expires=time.time()+600)
            return result
        finally:
            self.scan.release()

    def finish(self,uid,sid,b):
        keys,action=b['tokens'],b['action']
        if not isinstance(keys,list) or not 1<=len(keys)<=50 or len(set(keys))!=len(keys):
            raise ValueError('검수 목록을 다시 확인하세요.')
        due=None
        if action=='rent':
            due=b.get('due')
            if not isinstance(due,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',due) or date.fromisoformat(due)<today():
                raise ValueError('반납 예정일은 오늘부터 선택할 수 있습니다.')
        with self.lock, closing(self.connect()) as db, db:
            items=Counter()
            for key in keys:
                t=self.tokens.get(key)
                if not t or t[0]<=time.monotonic() or t[1:3]!=(uid,action) or t[4]!=sid:
                    raise ValueError('만료되거나 유효하지 않은 묶음을 삭제하고 다시 체크하세요.')
                items.update(t[3])
            db.execute("BEGIN IMMEDIATE")
            validate_stock(db,uid,action,items)
            db.executemany("INSERT INTO rentals(user_id,equipment_id,action,quantity,due) VALUES(?,?,?,?,?)",
                           [(uid,k,action,v,due) for k,v in items.items()])
            db.commit()
            for key in keys:
                del self.tokens[key]
        return {'ok':True}

class Web(Handler):
    def end_headers(self):
        self.send_header('X-Frame-Options','DENY')
        self.send_header('X-Content-Type-Options','nosniff')
        if hasattr(self,'cookie'):
            self.send_header('Set-Cookie','twin='+self.cookie+'; Path=/; HttpOnly; SameSite=Strict'+('' if self.cookie else '; Max-Age=0'))
        super().end_headers()

    def do_GET(self):
        self.handle_api(False)

    def do_POST(self):
        self.handle_api(True)

    def handle_api(self,post):
        s=self.server.service
        path=self.path
        try:
            host,port=self.server.server_address[:2]
            names={f'{host}:{port}'}
            if host=='127.0.0.1':
                names.add(f'localhost:{port}')
            if self.headers.get('Host') not in names:
                return self.reply({'error':'대시보드 접속 주소를 확인하세요.'},403)
            if not post and path in ASSETS:
                return super().do_GET()
            sid=SimpleCookie(self.headers.get('Cookie','')).get('twin')
            sid=sid.value if sid else ''
            if post:
                size=int(self.headers.get('Content-Length',0))
                if not 0<size<=16384 or self.headers.get('X-Twin')!='1':
                    raise ValueError('요청 형식 오류')
                b=json.loads(self.rfile.read(size))
                if not isinstance(b,dict):
                    raise ValueError('요청 형식 오류')
                if path in ('/api/join','/api/login'):
                    self.cookie=s.auth(b,path=='/api/join')
                    with s.lock:
                        s.sessions.pop(sid,None)
                    return self.reply({'ok':True})
                if path=='/api/logout':
                    with s.lock:
                        s.sessions.pop(sid,None)
                    self.cookie=''
                    return self.reply({'ok':True})
            with s.lock:
                now=time.monotonic()
                s.sessions={k:v for k,v in s.sessions.items() if v[1]>now}
                if sid not in s.sessions:
                    return self.reply({'error':'로그인이 필요합니다.'},401)
                uid=s.sessions[sid][0]
            if not post and path=='/api/state':
                return self.reply(s.personal(uid))
            if uid==ADMIN_ID:
                return self.reply({'error':'관리자는 현황과 이력만 조회할 수 있습니다.'},403)
            if post and b.get('uid')!=uid:
                return self.reply({'error':'계정이 바뀌었습니다.'},401)
            if not post and path in ('/camera/cam1','/camera/cam2'):
                return super().do_GET()
            if post and path=='/api/check':
                return self.reply(s.verify(uid,sid,b))
            if post and path=='/api/commit':
                return self.reply(s.finish(uid,sid,b))
            self.reply({'error':'잘못된 경로'},404)
        except (BrokenPipeError,ConnectionResetError):
            pass
        except ValueError as e:
            self.reply({'error':str(e)},400)
        except (TypeError,KeyError,OverflowError):
            self.reply({'error':'입력값을 확인하세요.'},400)
        except sqlite3.Error:
            self.reply({'error':'DB 처리 실패'},500)

def main():
    import argparse
    import contextlib
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--demo',action='store_true',help='로컬에서 예시 장비로 실습')
    mode.add_argument('--init-db',action='store_true',help='최초 1회 실장비용 빈 DB 생성 후 종료')
    mode.add_argument('--lan',type=ipaddress.IPv4Address,help='추가로 사용할 D3-G 실습망 IPv4 주소')
    args=parser.parse_args()
    if args.lan and (args.lan.is_loopback or args.lan.is_unspecified or args.lan.is_multicast
                     or args.lan.is_reserved or not args.lan.is_private):
        parser.error('D3-G에 할당된 사설 IPv4 주소를 지정하세요.')
    live_db=HERE/'twinsight.sqlite3'
    if args.init_db:
        try:
            init_database(live_db)
        except FileExistsError:
            parser.error('기존 twinsight.sqlite3 파일을 덮어쓰지 않습니다.')
        except (ValueError,OSError,sqlite3.Error) as error:
            parser.error(str(error))
        print('twinsight.sqlite3 생성 완료. 회원과 대여 이력은 비어 있습니다.')
        return
    demo=args.demo
    if not demo and not live_db.is_file():
        parser.error('먼저 python v3.py --init-db 를 실행하세요. PC 예시는 python v3.py --demo')
    s=Twin(HERE/'demo.sqlite3' if demo else live_db,demo,None if demo else HERE/'aig_verify.py')
    try:
        # Remove the optional secret before starting MQTT or any verifier subprocess.
        s.setup(admin_password=os.environ.pop('TWINSIGHT_ADMIN_PASSWORD',None))
    except ValueError as error:
        parser.error(str(error))
    with contextlib.ExitStack() as stack:
        hosts=['127.0.0.1'] + ([str(args.lan)] if args.lan else [])
        servers=[]
        for host in hosts:
            server=stack.enter_context(ThreadingHTTPServer((host,8082),Web))
            server.service=s
            servers.append(server)
        if not demo:
            from common import connect, topic
            s.topic=topic
            s.mqtt=connect('rental-v3',s.on_message,[topic(c,k) for c in CAMERAS for k in ('frame','capture')])
        for server in servers[1:]:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            stack.callback(server.shutdown)
        print(' '.join('http://'+h+':8082' for h in hosts),flush=True)
        servers[0].serve_forever()

if __name__=='__main__':
    main()

from tempfile import TemporaryDirectory
from pathlib import Path
from v3 import Twin, Web, today, AFFILIATIONS, ADMIN_NAME, digest, create_schema, init_database
from enroll import enroll, rename
from contextlib import closing
import sqlite3
import json
from datetime import timedelta
from types import SimpleNamespace
from io import BytesIO
import secrets

def reject(fn):
    try: fn()
    except (ValueError,sqlite3.IntegrityError): return
    raise AssertionError('unexpected success')

with TemporaryDirectory() as t:
    s=Twin(Path(t)/'test.sqlite3',True)
    s.setup()
    s.setup()
    with closing(s.connect()) as db,db:
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0]==0
        db.execute("INSERT INTO users(name) VALUES ('테스트A'), ('테스트B')")
        reject(lambda:enroll(db,1,AFFILIATIONS[0],'123'))
        enroll(db,1,AFFILIATIONS[0],'1234')
        reject(lambda:rename(db,1,ADMIN_NAME.upper()))
        reject(lambda:enroll(db,2,'other','temporary'))
    a=s.auth(dict(name='테스트A',password='1234'),False)
    assert s.sessions[a][0]==1 and s.personal(1)['affiliation']==AFFILIATIONS[0]
    reject(lambda:s.auth(dict(number='0001',password='temporary'),False))
    reject(lambda:s.auth(dict(name='테스트',password='temporary'),True))
    reject(lambda:s.auth(dict(name='테스트',affiliation='other',password='temporary'),True))
    reject(lambda:s.auth(dict(name='테스트',affiliation=AFFILIATIONS[1],password='123'),True))
    b=s.auth(dict(name='테스트',affiliation=AFFILIATIONS[1],password='temporary'),True)
    assert s.sessions[b][0]==3 and s.personal(3)['affiliation']==AFFILIATIONS[1]
    reject(lambda:s.auth(dict(name=' 테스트 ',affiliation=AFFILIATIONS[0],password='anotherPW'),True))
    reject(lambda:s.auth(dict(name='테스트',password='incorrect'),False))
    with closing(s.connect()) as db:
        assert db.execute('SELECT COUNT(*) FROM users').fetchone()[0]==3
    assert s.sessions[s.auth(dict(name='테스트',password='temporary'),False)][0]==3
    def check(label='sample'):
        return s.verify(1,a,dict(action='rent',samples=[label,label]))['token']
    x=check()
    y=check()
    def commit(keys,uid=1,sid=a):
        return s.finish(uid,sid,dict(tokens=keys,action='rent',due=str(today())))
    reject(lambda:commit([x,x]))
    reject(lambda:commit([x],3,b))
    reject(lambda:commit([x,y]))
    assert not s.personal(1)['history']
    commit([x])
    reject(lambda:commit([x]))
    reject(lambda:commit([y]))
    assert s.personal(1)['loans'][0]['quantity']==2 and not s.personal(3)['history']
    assert not s.verify(3,b,dict(action='return',samples=['sample','']))['token']
    print('DB PASS')

def api(service,sid,path,body=None):
    stream=BytesIO(json.dumps(body).encode())
    handler=SimpleNamespace(server=SimpleNamespace(service=service,server_address=('127.0.0.1',8082)),path=path,rfile=stream,
                            headers={'Host':'127.0.0.1:8082','Cookie':'twin='+sid,'X-Twin':'1',
                                     'Content-Length':str(len(stream.getvalue()))},
                            reply=lambda payload,status=200:(status,payload))
    return Web.handle_api(handler,body is not None)

with TemporaryDirectory() as t:
    s=Twin(Path(t)/'admin.sqlite3',True)
    test_secret=secrets.token_hex(16)
    s.setup()
    reject(lambda:s.auth(dict(name=ADMIN_NAME,password=test_secret),False))
    reject(lambda:s.setup(admin_password='abc'))
    s.setup(admin_password=test_secret)
    reject(lambda:s.auth(dict(name=ADMIN_NAME.upper(),affiliation=AFFILIATIONS[0],password='1234'),True))
    reject(lambda:s.auth(dict(name=ADMIN_NAME,password='wrong'),False))
    admin=s.auth(dict(name=ADMIN_NAME,password=test_secret),False)
    status,state=api(s,admin,'/api/state')
    assert status==200 and state['admin'] and not state['loans'] and not state['history']
    assert api(s,admin,'/api/check',{'uid':0})[0]==403
    assert api(s,admin,'/api/commit',{'uid':0})[0]==403
    assert api(s,admin,'/camera/cam1')[0]==403
    with closing(s.connect()) as db:
        for table in ('users','accounts','rentals'):
            assert db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0
    first=s.auth(dict(name='사용자1',affiliation=AFFILIATIONS[0],password='1234'),True)
    second=s.auth(dict(name='사용자2',affiliation=AFFILIATIONS[1],password='x'*300),True)
    assert s.sessions[s.auth(dict(name='사용자2',password='x'*300),False)][0]==2
    def day(n):
        return str(today()+timedelta(days=n))
    with closing(s.connect()) as db,db:
        db.executemany("""INSERT INTO rentals(user_id,equipment_id,action,quantity,due,created_at)
                         VALUES(?,?,?,?,?,?)""", [
            (1,1,'rent',2,day(-3),day(-7)+' 08:00:00'),
            (2,1,'rent',1,day(-2),day(-6)+' 08:00:00'),
            (1,1,'rent',1,day(0),day(-5)+' 08:00:00'),
            (1,1,'return',1,None,day(-3)+' 14:59:59'),
            (1,1,'return',1,None,day(-3)+' 15:00:00'),
        ])
    _,state=api(s,admin,'/api/state')
    assert len(state['history'])==5 and len(state['loans'])==2
    late,due_today=state['loans']
    assert late['user_id']==2 and late['overdue'] and late['days_overdue']==2
    assert due_today['user_id']==1 and not due_today['overdue'] and due_today['days_overdue']==0
    old=state['history'][-1]
    assert old['outstanding']==0 and old['late_returned']==1 and old['quantity']==2
    assert old['returned_at']==day(-2)+' 00:00:00'
    assert old['name']=='사용자1' and old['affiliation']==AFFILIATIONS[0]
    _,mine=api(s,second,'/api/state')
    assert not mine['admin'] and len(mine['history'])==1 and len(mine['loans'])==1
    assert api(s,first,'/api/check',{'uid':0})[0]==401
    assert api(s,first,'/api/state')[1]['admin']==False
    s.setup(admin_password='')
    reject(lambda:s.auth(dict(name=ADMIN_NAME,password=test_secret),False))
    assert api(s,admin,'/api/state')[0]==401
    print('ADMIN PASS')

def migrate_test(same_password):
    with TemporaryDirectory() as t:
        s=Twin(Path(t)/'migration.sqlite3',True)
        pw1=secrets.token_hex(16)
        pw2=pw1 if same_password else secrets.token_hex(16)
        with closing(s.connect()) as db,db:
            create_schema(db)
            db.execute("INSERT INTO users(name) VALUES('동명이인'),('동명이인')")
            db.execute("INSERT INTO equipment(label,name,total) VALUES('sample','예시 장비',3)")
            db.execute("""CREATE TABLE accounts(number TEXT PRIMARY KEY, user_id INTEGER UNIQUE NOT NULL
                REFERENCES users(id),salt BLOB NOT NULL,hash BLOB NOT NULL)""")
            old=[]
            for uid,pw in enumerate((pw1,pw2),1):
                salt=bytes([uid])*16
                old.append((uid,salt,digest(pw,salt)))
                db.execute('INSERT INTO accounts VALUES(?,?,?,?)',(str(uid).zfill(4),*old[-1]))
            db.execute("INSERT INTO rentals(user_id,equipment_id,action,quantity) VALUES(2,1,'rent',1)")
        s.setup()
        s.setup()
        with closing(s.connect()) as db:
            assert [tuple(r) for r in db.execute('SELECT user_id,salt,hash FROM accounts ORDER BY user_id')]==old
            assert not db.execute('PRAGMA foreign_key_check').fetchall()
            assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        def login(pw,name='동명이인'):
            return s.sessions[s.auth(dict(name=name,password=pw),False)][0]
        reject(lambda:s.auth(dict(name='동명이인',affiliation=AFFILIATIONS[0],password='newSecret'),True))
        if same_password:
            reject(lambda:login(pw1))
        else:
            assert login(pw1)==1 and login(pw2)==2
        with closing(s.connect()) as db:
            rename(db,2,'새이름')
            reject(lambda:rename(db,1,'새이름'))
        assert login(pw1)==1 and login(pw2,'새이름')==2
        assert s.personal(2)['name']=='새이름' and s.personal(2)['affiliation']==''
        assert not s.personal(1)['loans'] and s.personal(2)['loans'][0]['quantity']==1

migrate_test(False)
migrate_test(True)
print('MIGRATION PASS')

with TemporaryDirectory() as t:
    s=Twin(Path(t)/'demo.sqlite3',True)
    items=[dict(label=f'label{i}',name=f'장비{i}',total=10) for i in range(10)]
    (Path(t)/'equipment.json').write_text(json.dumps(items),encoding='utf-8')
    s.setup()
    s.setup()
    assert [r['label'] for r in s.personal(0)['equipment']]==[r['label'] for r in items]
    print('CATALOG PASS')

with TemporaryDirectory() as t:
    db_path=Path(t)/'twinsight.sqlite3'
    catalog=Path(t)/'equipment.json'
    item=dict(label='camera',name='테스트 장비',total=2)
    catalog.write_text(json.dumps([item,item]),encoding='utf-8')
    reject(lambda:init_database(db_path))
    assert not db_path.exists()
    catalog.write_text(json.dumps([item]),encoding='utf-8')
    init_database(db_path)
    s=Twin(db_path,False)
    s.setup()
    with closing(s.connect()) as db:
        for table in ('users','accounts','rentals'):
            assert db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0
        assert db.execute('SELECT total FROM equipment').fetchone()[0]==2
    s.auth(dict(name='사용자',affiliation=AFFILIATIONS[0],password=secrets.token_hex(16)),True)
    before=db_path.read_bytes()
    try:
        init_database(db_path)
    except FileExistsError:
        pass
    else:
        raise AssertionError('must reject existing database')
    assert db_path.read_bytes()==before
    print('INIT PASS')

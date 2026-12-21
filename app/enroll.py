"""Register an existing roster ID in person on the copied D3-G server."""
import getpass
import secrets
import sqlite3
import sys
from contextlib import closing
from v3 import HERE, AFFILIATIONS, check_affiliation, member_name, check_password, digest

def enroll(db,uid,affiliation,password):
    check_affiliation(affiliation)
    check_password(password)
    user=db.execute('SELECT name FROM users WHERE id=?',(uid,)).fetchone()
    if not user:
        raise ValueError('명단에 없는 사용자입니다.')
    name=member_name(user[0])
    salt=secrets.token_bytes(16)
    with db:
        db.execute('INSERT INTO accounts(user_id,login_name,affiliation,salt,hash) VALUES (?,?,?,?,?)',
                   (uid,name,affiliation,salt,digest(password,salt)))

def rename(db,uid,name):
    name=member_name(name)
    with db:
        if not db.execute('UPDATE accounts SET login_name=? WHERE user_id=?',(name,uid)).rowcount:
            raise ValueError('가입한 사용자 ID가 아닙니다.')
        db.execute('UPDATE users SET name=? WHERE id=?',(name,uid))

if __name__=='__main__':
    with closing(sqlite3.connect((HERE/'twinsight.sqlite3').as_uri()+'?mode=rw',uri=True)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        if sys.argv[1:]==['--duplicates']:
            print('동명이인 ID와 이름입니다. 본인 확인 후 python3 enroll.py --rename ID 로 실행하세요.')
            for row in db.execute('''SELECT user_id,login_name FROM accounts WHERE login_name IN
                    (SELECT login_name FROM accounts GROUP BY login_name HAVING COUNT(*)>1)
                    ORDER BY login_name,user_id'''):
                print(*row)
            sys.exit()
        if len(sys.argv)==3 and sys.argv[1]=='--rename' and sys.argv[2].isdigit():
            uid=int(sys.argv[2])
            row=db.execute('SELECT login_name FROM accounts WHERE user_id=?',(uid,)).fetchone()
            if not row:
                sys.exit('가입한 사용자 ID가 아닙니다.')
            print(uid,row[0])
            if input('본인을 확인했으면 변경 대상 ID를 다시 입력하세요. ')!=str(uid):
                sys.exit('취소했습니다.')
            try:
                rename(db,uid,input('새 로그인 이름 '))
            except ValueError as e:
                sys.exit(str(e))
            except sqlite3.IntegrityError:
                sys.exit('이미 가입한 이름입니다.')
            sys.exit()
        if len(sys.argv)!=2 or not sys.argv[1].isdigit():
            print('미연결 ID와 이름입니다. 본인 확인 후 python3 enroll.py ID 로 실행하세요.')
            for row in db.execute('SELECT id,name FROM users WHERE id NOT IN (SELECT user_id FROM accounts) ORDER BY id'):
                print(*row)
            sys.exit()
        uid=int(sys.argv[1])
        user=db.execute('SELECT name FROM users WHERE id=?',(uid,)).fetchone()
        if not user or db.execute('SELECT 1 FROM accounts WHERE user_id=?',(uid,)).fetchone():
            sys.exit('이미 연결되었거나 존재하지 않는 ID입니다.')
        print(uid,user[0])
        if input('본인을 확인했으면 대상 ID를 다시 입력하세요. ')!=str(uid):
            sys.exit('취소했습니다.')
        for i,label in enumerate(AFFILIATIONS,1):
            print(i,label)
        selection=input('소속을 선택하세요 (1 또는 2) ')
        if selection not in ('1','2'):
            sys.exit('소속을 확인하세요.')
        pw=getpass.getpass('본인이 비밀번호 입력 (4자 이상) ')
        if pw!=getpass.getpass('비밀번호 확인 '):
            sys.exit('비밀번호가 다릅니다.')
        try:
            enroll(db,uid,AFFILIATIONS[int(selection)-1],pw)
        except ValueError as e:
            sys.exit(str(e))
        except sqlite3.IntegrityError:
            sys.exit('이미 가입한 이름 또는 ID입니다.')
        print('기존 명단 ID에 연결했습니다.')

// Optional browser smoke test. Run `node test_ui.cjs` after installing Playwright.
const assert = require('node:assert/strict')
const { spawn } = require('node:child_process')
const { randomBytes } = require('node:crypto')
const { once } = require('node:events')
const { createInterface } = require('node:readline')
const { chromium } = require('playwright')

// Bind a fresh loopback port and keep all writes out of the working database.
const server = `
import os, shutil, sys, tempfile, threading
from pathlib import Path
from v3 import Twin, Web, ThreadingHTTPServer
with tempfile.TemporaryDirectory() as folder:
    shutil.copyfile('equipment.json', Path(folder) / 'equipment.json')
    service = Twin(Path(folder) / 'test.sqlite3', True)
    service.setup(admin_password=os.environ.pop('TWINSIGHT_ADMIN_PASSWORD'))
    with ThreadingHTTPServer(('127.0.0.1', 0), Web) as http:
        http.service = service
        threading.Thread(target=http.serve_forever, daemon=True).start()
        print('http://127.0.0.1:' + str(http.server_port))
        sys.stdin.read()
        http.shutdown()
`

async function test(browser, url, adminPassword) {
  const page = await browser.newPage()
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  page.setDefaultTimeout(8000)
  const click = name => page.getByRole('button', { name, exact: true }).click()
  const visible = text => page.getByText(text, { exact: true }).first().waitFor()
  const credentials = async (name, password) => {
    await page.fill('[name=name]', name)
    await page.fill('[name=password]', password)
  }
  const check = async () => {
    await page.selectOption('#sample1', 'web_camera')
    await page.selectOption('#sample2', 'pi')
    await click('체크하고 목록에 추가')
    await page.locator('.batch').waitFor()
    assert.equal(await page.locator('.summary strong').innerText(), '2개')
  }

  await page.goto(url)
  await click('회원가입')
  const user = '테스트' + randomBytes(4).toString('hex')
  const password = randomBytes(16).toString('hex')
  await credentials(user, password)
  await page.selectOption('[name=affiliation]', { index: 1 })
  await click('가입하고 시작하기')
  await check()
  await click('대여 내역 확인')
  await click('내일')
  await click('대여 확정')
  await visible('대여 완료 · 2개')
  await visible('반납하러 가기')
  assert.equal(await page.locator('.loan').count(), 2)

  await click('로그아웃')
  await credentials('twinsight', adminPassword)
  await click('로그인')
  await visible('장비 대여 관리')
  assert.equal(await page.locator('#adminRows tbody tr').count(), 2)
  await click('로그아웃')

  await credentials(user, password)
  await click('로그인')
  await click('반납하러 가기')
  await check()
  await click('반납 내역 확인')
  await click('반납 확정')
  await visible('반납 완료 · 2개')
  await visible('미반납 장비가 없습니다.')
  await page.setViewportSize({ width: 390, height: 844 })
  await click('재고 현황')
  await visible('장비 10종')
  assert.equal(await page.locator('td .equipment-art').count(), 10)
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await click('로그아웃')
  await visible('회원가입')
  assert.equal((await page.request.get(url + '/api/state')).status(), 401)
  assert.deepEqual(errors, [])
}

async function main() {
  const adminPassword = randomBytes(24).toString('hex')
  const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3')
  const child = spawn(python, ['-B', '-u', '-c', server], {
    cwd: __dirname,
    stdio: ['pipe', 'pipe', 'inherit'],
    env: { ...process.env, TWINSIGHT_ADMIN_PASSWORD: adminPassword }
  })
  const output = createInterface({ input: child.stdout })
  const closed = once(child, 'close')
  try {
    const { value: url } = await output[Symbol.asyncIterator]().next()
    if (!url) throw new Error('Test server failed to start')
    assert.match(url, /^http:\/\/127\.0\.0\.1:\d+$/)
    const browser = await chromium.launch({ channel: process.env.PLAYWRIGHT_CHANNEL })
    try {
      await test(browser, url, adminPassword)
    } finally {
      await browser.close()
    }
  } finally {
    child.stdin.end()
    output.close()
    const [code] = await closed
    assert.equal(code, 0, 'Test server exited unexpectedly')
  }
  console.log('UI PASS')
}

main().catch(error => {
  console.error(error)
  process.exitCode = 1
})

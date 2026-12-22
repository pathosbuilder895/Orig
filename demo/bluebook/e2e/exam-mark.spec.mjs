/**
 * exam-mark.spec.mjs: Original does not mark a sealed exam (2026-12-22).
 *
 * Whatever a student has on file, with writing consistency on, the seal is
 * stored as SUBMITTED with no score and the student's page never asks Original
 * for one. The seal used to choose FLAGGED, INCONCLUSIVE or SUBMITTED from a
 * number computed in the student's browser.
 *
 * Each test gets its own workspace, so its submissions never show up in another
 * spec's Submissions list.
 */

import { isolatedTest as test, expect } from './fixtures/tenancy.mjs'
import { addBaselineFor, studentLogin, studentStorageState } from './fixtures/api-setup.mjs'
import { confirmSeal } from './fixtures/seal.mjs'

const staffAuth = testTenant => ({ Authorization: `Bearer ${testTenant.staff.token}` })

const ESSAY =
  'Kant argues that a maxim is morally permissible only if one could will ' +
  'it to become a universal law without contradiction, grounding duty in ' +
  'reason rather than outcome and separating obligation from inclination.'

const SAMPLES = [
  'An earlier verified writing sample establishing this student’s baseline voice profile for comparison.',
  'A second approved piece in which the student reflects on duty, consequence and the shape of a good argument.',
  'A third approved essay where the student weighs inclination against obligation in ordinary moral choices.',
]

async function createExam(request, testTenant, title) {
  const res = await request.post('/bluebook/exams', {
    headers: staffAuth(testTenant),
    data: {
      title, course: 'PHIL 301A', duration: 120, minWords: 12, maxWords: 5000,
      prompt: 'Discuss.', status: 'PUBLISHED',
      conditions: { aiDetect: true },
    },
  })
  expect(res.ok()).toBe(true)
  return res.json()
}

async function sealAsNewStudent({ browser, request, testTenant }, samples, title) {
  const student = await studentLogin(request, { staffToken: testTenant.staff.token })
  for (const text of samples) {
    await addBaselineFor(request, student.student_id, testTenant.staff.token, { text })
  }
  const exam = await createExam(request, testTenant, title)
  const candidate = `Mark ${samples.length} ${Date.now()}`

  const context = await browser.newContext({
    storageState: studentStorageState(testTenant.baseURL, student),
  })
  const page = await context.newPage()
  await page.addInitScript(([examArg, studentId, cand]) => {
    localStorage.setItem('bluebook_student_id', studentId)
    window.BB_EXAM_CONFIG = {
      id: examArg.id, title: examArg.title, course: examArg.course,
      courseTitle: examArg.course, candidate: cand, duration: 7200,
      minWords: 12, maxWords: null, blockWeb: false, blockCopy: false, spellChk: true,
      aiDetect: true, // writing consistency is off by default
    }
  }, [exam, student.student_id, candidate])
  const originalCalls = []
  page.on('request', r => { if (/^\/students\//.test(new URL(r.url()).pathname)) originalCalls.push(r.url()) })
  await page.goto('/bluebook/')
  await page.waitForLoadState('networkidle')
  await page.locator('button', { hasText: /begin|continue|enter|start/i }).first().click()
  const box = page.locator('textarea[placeholder="Begin writing here…"]')
  await expect(box).toBeVisible({ timeout: 10_000 })
  await box.focus()
  await page.keyboard.type(ESSAY, { delay: 1 })
  await page.locator('button', { hasText: /Seal & Submit|Sealing/ }).click()
  await confirmSeal(page)
  await expect(page.getByText('✓ Delivered to your teacher')).toBeVisible({ timeout: 60_000 })
  expect(originalCalls).toEqual([])
  await context.close()

  const res = await request.get('/bluebook/submissions', { headers: staffAuth(testTenant) })
  expect(res.ok()).toBe(true)
  const { submissions } = await res.json()
  const mine = submissions.find(s => s.exam_id === exam.id)
  expect(mine).toBeTruthy()
  return mine
}

test.describe('A sealed exam carries no mark from Original @original', () => {
  for (const n of [1, 3]) {
    test(`${n} approved past ${n === 1 ? 'paper' : 'papers'}: SUBMITTED, with no score`, async ({
      browser, request, testTenant,
    }) => {
      test.setTimeout(90_000)
      const sub = await sealAsNewStudent({ browser, request, testTenant }, SAMPLES.slice(0, n), `Unmarked exam ${n}`)
      expect(sub.status).toBe('SUBMITTED')
      expect(sub.aiScore ?? null).toBeNull()
    })
  }
})

/**
 * tablet-marking.spec.mjs: marking papers on a tablet and bringing them back.
 *
 *   - The class PDF downloads without names; the marked copy comes back and
 *     each page goes to its own student; the typed mark is saved with it.
 *   - The student sees their marked pages only after results are released.
 *   - A page the teacher added is never placed without the teacher.
 *   - Written feedback typed before is kept.
 *
 * The "tablet" here is a byte-for-byte copy of the PDF, with a blank page added
 * where a test needs one: whether ink survives is pinned in
 * tests/test_marked_papers.py.
 */

import { test, expect } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import { createCourse, provisionTenantWithStaff, staffStorageState, studentStorageState } from './fixtures/api-setup.mjs'

const uid = () => `${process.pid}-${Date.now()}-${Math.floor(Math.random() * 1e6)}`
const ANSWER = 'Macbeth had the idea already, and the witches only said it aloud for him. '.repeat(6)

async function workspace(request, names = ['Ana Ruiz', 'Ben Osei']) {
  const id = uid()
  const { tenant, staff } = await provisionTenantWithStaff(request)
  const teacher = { Authorization: `Bearer ${staff.token}` }
  const course = await createCourse(request, staff.token, { name: `Tablet course ${id}` })
  const examTitle = `Tablet exam ${id}`
  const created = await request.post('/bluebook/exams', {
    headers: teacher,
    data: { title: examTitle, course: course.code, course_id: course.id, duration: 30, questions: ['Who is to blame?'], status: 'ACTIVE' },
  })
  const examId = (await created.json()).id
  const students = []
  for (const [i, name] of names.entries()) {
    const added = await request.post(`/bluebook/courses/${encodeURIComponent(course.id)}/students`, {
      headers: teacher, data: { students: [{ email: `tablet-${i}-${id}@e2e.test`, name }] },
    })
    const invite = new URL((await added.json()).students[0].invite_path, 'http://x').searchParams.get('invite')
    const student = await (await request.post('/auth/invite/redeem', { data: { token: invite, password: 'e2e-passw0rd!' } })).json()
    const h = { Authorization: `Bearer ${student.token}` }
    await request.post(`/bluebook/me/exams/${encodeURIComponent(examId)}/start`, { headers: h })
    const sealed = await request.post('/bluebook/submissions', {
      headers: h,
      data: {
        exam_id: examId, student_id: student.student_id, candidate: name, word_count: 80, time_min: 12,
        text: ANSWER, answers: [ANSWER], submission_uuid: `uuid-${i}-${id}`, warnings: [],
      },
    })
    expect(sealed.status(), await sealed.text()).toBe(201)
    students.push({ ...student, name, submission: (await sealed.json()).id })
  }
  return { tenant, staff, teacher, examTitle, examId, students }
}

async function openTablet(browser, baseURL, { tenant, staff, examTitle }) {
  const ctx = await browser.newContext({
    storageState: staffStorageState(baseURL, { token: staff.token, role: 'professor', tenant_id: tenant.tenant_id }),
  })
  const page = await ctx.newPage()
  await page.addInitScript(() => localStorage.setItem('original_products', JSON.stringify(['bluebook'])))
  await page.goto('/bluebook/')
  await page.getByRole('button', { name: 'Collections' }).first().click()
  await page.getByRole('button', { name: examTitle }).click()
  await page.getByRole('button', { name: 'Mark on a tablet' }).click()
  return { ctx, page }
}

const classPdf = async (request, ws) =>
  (await request.get(`/bluebook/exams/${ws.examId}/marking-pdf`, { headers: ws.teacher })).body()

const upload = (page, buffer) =>
  page.getByTestId('marked-pdf').setInputFiles({ name: 'marked.pdf', mimeType: 'application/pdf', buffer })

test.describe('Marking on a tablet', () => {
  test('papers go out, come back matched, and reach the student only after release', async ({ browser, request, baseURL }) => {
    const ws = await workspace(request)
    const [ana] = ws.students
    await request.patch(`/bluebook/submissions/${ana.submission}/feedback`, { headers: ws.teacher, data: { mark: '', feedback: 'See me about act two.' } })
    const { ctx, page } = await openTablet(browser, baseURL, ws)

    const [download] = await Promise.all([
      page.waitForEvent('download'),
      page.getByRole('button', { name: 'Download the class PDF' }).click(),
    ])
    expect(download.suggestedFilename()).toMatch(/to-mark\.pdf$/)

    await upload(page, await classPdf(request, ws))
    await expect(page.getByTestId('marked-summary')).toHaveText('2 pages, all matched to 2 students.')
    // Pages are drawn as they come into view.
    await page.locator('.bb-marked-row').first().scrollIntoViewIfNeeded()
    await expect(page.locator('canvas[data-drawn]').first()).toBeVisible()
    const row = page.locator('.bb-marked-row').filter({ hasText: 'Ana Ruiz' })
    await row.getByLabel('Mark (optional)').fill('17/20')

    const results = await new AxeBuilder({ page }).include('.bb-tablet').withTags(['wcag2a', 'wcag2aa']).analyze()
    expect(results.violations, JSON.stringify(results.violations, null, 2)).toEqual([])

    await page.getByRole('button', { name: 'Save 2 papers' }).click()
    await expect(page.getByText('Saved the marked pages of 2 papers. Students see them once you release results.')).toBeVisible()
    const saved = await (await request.get(`/bluebook/submissions/${ana.submission}`, { headers: ws.teacher })).json()
    expect([saved.mark, saved.feedback, saved.marked_pages]).toEqual(['17/20', 'See me about act two.', 1])

    // The teacher's reader shows the pages, and can remove them.
    await page.getByRole('row').filter({ hasText: 'Ben Osei' }).getByRole('button', { name: 'Read & mark' }).click()
    await expect(page.getByRole('img', { name: 'Marked page 1 of 1' })).toBeVisible()
    page.once('dialog', d => d.accept())
    await page.getByRole('button', { name: 'Remove marked pages' }).click()
    await expect(page.getByRole('heading', { name: 'Marked pages' })).toHaveCount(0)

    // The student: nothing before release, the pages after.
    const sctx = await browser.newContext({ storageState: studentStorageState(baseURL, ana) })
    const mine = await sctx.newPage()
    await mine.addInitScript(() => {
      localStorage.setItem('original_role', 'student')
      localStorage.setItem('original_products', JSON.stringify(['bluebook']))
    })
    const openMine = async () => {
      await mine.goto('/bluebook/')
      await mine.getByRole('button', { name: 'Read' }).click()
      await expect(mine.getByRole('heading', { name: 'Result' })).toBeVisible()
    }
    await openMine()
    await expect(mine.getByText('Your teacher has not released results')).toBeVisible()
    await expect(mine.getByText('marked by your teacher')).toHaveCount(0)
    await page.getByRole('button', { name: 'Release results' }).click()
    await expect(page.getByText('Results released.')).toBeVisible()
    await openMine()
    await expect(mine.getByRole('heading', { name: 'Your paper, marked by your teacher' })).toBeVisible()
    await expect(mine.locator('canvas[data-drawn]')).toBeVisible()
    await sctx.close()
    await ctx.close()
  })

  test('a page with no code waits for the teacher', async ({ browser, request, baseURL }) => {
    const ws = await workspace(request)
    const { ctx, page } = await openTablet(browser, baseURL, ws)
    const [ana] = ws.students
    // The answer a PDF with one added page gets (tests/test_marked_papers.py).
    await page.route('**/marked-papers/check', async route => {
      const r = await route.fetch(); const body = await r.json()
      body.pages[1] = { page: 2, submission_id: null, suggested: ana.submission }
      await route.fulfill({ response: r, json: body })
    })
    await upload(page, await classPdf(request, ws))
    await expect(page.getByTestId('marked-summary')).toHaveText('2 pages: 1 matched to 1 student, 1 needs you.')
    await expect(page.getByRole('button', { name: 'Save 1 paper' })).toBeDisabled()
    await page.getByRole('button', { name: 'Put with Paper 1, Ana Ruiz' }).click()
    await page.getByRole('button', { name: 'Save 1 paper' }).click()
    await expect(page.getByText('Saved the marked pages of 1 paper.')).toBeVisible()
    const saved = await (await request.get(`/bluebook/submissions/${ana.submission}`, { headers: ws.teacher })).json()
    expect(saved.marked_pages).toBe(2)
    await ctx.close()
  })

  test('a file that is not a PDF says what to do', async ({ browser, request, baseURL }) => {
    const ws = await workspace(request, ['Ana Ruiz'])
    const { ctx, page } = await openTablet(browser, baseURL, ws)
    await upload(page, Buffer.from('hello'))
    await expect(page.getByRole('alert')).toContainText('Export it from the tablet')
    await ctx.close()
  })
})

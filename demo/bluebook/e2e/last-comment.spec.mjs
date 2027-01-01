/**
 * last-comment.spec.mjs: the teacher's last comment beside the student's next
 * paper. Fictional student and writing. LAST_COMMENT_SHOTS=<folder> also saves
 * pictures of the reader at laptop and phone width.
 */

import { test, expect } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import { createCourse, provisionTenantWithStaff, staffStorageState } from './fixtures/api-setup.mjs'

const COMMENT = 'Show me where the evidence is. You make three claims about Scrooge but quote the book only once. Next time, put a line from the text after each claim.'
const PAPERS = [
  ['My summer, first piece', 'We went to the lake and my uncle let me steer the boat.', 'B', 'A real voice here. Tell me more about the boat.', true],
  ['Who changes Scrooge?', 'I think the last ghost changes Scrooge the most, because it frightens him.', 'B+', COMMENT, true],
  ['Is Lady Macbeth to blame?', [
    'Lady Macbeth is partly to blame, but Macbeth is the one who chooses.',
    'At the start she pushes him. She says he should “look like the innocent flower, but be the serpent under it.” This shows that she is planning how he should lie before he has decided to do anything.',
    'But Macbeth already had the idea. When the witches speak to him he starts thinking about murder on his own. Nobody told him to think that.',
    'In the end she cannot sleep and she keeps washing her hands. I think she started it, but he is more to blame, because he kept going when she could not.',
  ].join('\n\n')],
]

async function workspace(request) {
  const id = `${process.pid}-${Date.now()}-${Math.floor(Math.random() * 1e6)}`
  const { tenant, staff } = await provisionTenantWithStaff(request)
  const teacher = { Authorization: `Bearer ${staff.token}` }
  const course = await createCourse(request, staff.token, { name: `English ${id}` })
  const added = await request.post(`/bluebook/courses/${encodeURIComponent(course.id)}/students`, {
    headers: teacher, data: { students: [{ email: `last-${id}@e2e.test`, name: 'Sample Student' }] },
  })
  const invite = new URL((await added.json()).students[0].invite_path, 'http://x').searchParams.get('invite')
  const student = await (await request.post('/auth/invite/redeem', { data: { token: invite, password: 'e2e-passw0rd!' } })).json()
  const asStudent = { Authorization: `Bearer ${student.token}` }
  for (const [title, text, mark, feedback, release] of PAPERS) {
    const exam = await (await request.post('/bluebook/exams', {
      headers: teacher, data: { title, course: course.code, course_id: course.id, duration: 30, status: 'ACTIVE' },
    })).json()
    await request.post(`/bluebook/me/exams/${encodeURIComponent(exam.id)}/start`, { headers: asStudent })
    const sealed = await request.post('/bluebook/submissions', {
      headers: asStudent,
      data: { exam_id: exam.id, student_id: student.student_id, word_count: text.split(/\s+/).length, time_min: 25, text },
    })
    expect(sealed.status(), await sealed.text()).toBe(201)
    if (!feedback) continue
    await request.patch(`/bluebook/submissions/${(await sealed.json()).id}/feedback`, { headers: teacher, data: { mark, feedback } })
    if (release) await request.post(`/bluebook/exams/${encodeURIComponent(exam.id)}/release`, { headers: teacher })
  }
  return { tenant, staff }
}

async function openReader(browser, baseURL, { tenant, staff }, title, options = {}) {
  const ctx = await browser.newContext({
    ...options,
    storageState: staffStorageState(baseURL, { token: staff.token, role: 'professor', tenant_id: tenant.tenant_id }),
  })
  const page = await ctx.newPage()
  await page.addInitScript(() => localStorage.setItem('original_products', JSON.stringify(['bluebook'])))
  await page.goto('/bluebook/')
  await page.getByRole('button', { name: 'Collections' }).first().click()
  await page.getByRole('button', { name: title }).click()
  await page.getByRole('button', { name: 'Read & mark' }).click()
  await expect(page.getByRole('heading', { name: 'Sample Student' })).toBeVisible()
  return { ctx, page, reader: page.locator('.bb-reader') }
}

test.describe('Your last comment, beside the next paper', () => {
  test('it is there when the paper opens, and reading the old paper keeps the new mark', async ({ browser, request, baseURL }) => {
    const ws = await workspace(request)
    const { ctx, page, reader } = await openReader(browser, baseURL, ws, PAPERS[2][0], { viewport: { width: 1366, height: 900 }, deviceScaleFactor: 2 })
    const last = reader.getByRole('complementary', { name: 'Your last comment to this student' })
    await expect(last.getByRole('heading', { name: 'Your last comment to this student' })).toBeVisible()
    await expect(last.getByText(COMMENT)).toBeVisible()
    await expect(last.getByText(/Released to the student before they started this paper/)).toBeVisible()
    await expect(reader.getByRole('heading', { name: 'Other earlier papers, same school year' })).toBeVisible()
    await expect(reader.getByText('A real voice here. Tell me more about the boat.')).toBeVisible()
    // Beside the paper, not under it.
    const [paper, beside] = [await reader.locator('.bb-paper').first().boundingBox(), await last.boundingBox()]
    expect(beside.x).toBeGreaterThan(paper.x + paper.width - 1)
    if (process.env.LAST_COMMENT_SHOTS) {
      await page.setViewportSize({ width: 1366, height: 1150 })
      await reader.evaluate(el => el.scrollIntoView())
      await page.screenshot({ path: `${process.env.LAST_COMMENT_SHOTS}/laptop.png` })
    }

    await page.getByLabel('Mark (optional)').fill('A-')
    await last.getByRole('button', { name: 'Read that paper: Who changes Scrooge?' }).click()
    await expect(last.getByText(PAPERS[1][1])).toBeVisible()
    await expect(page.getByLabel('Mark (optional)')).toHaveValue('A-')
    const results = await new AxeBuilder({ page }).include('.bb-reader').withTags(['wcag2a', 'wcag2aa']).analyze()
    expect(results.violations, JSON.stringify(results.violations, null, 2)).toEqual([])
    await ctx.close()
  })

  test('on a phone it comes first and nothing scrolls sideways', async ({ browser, request, baseURL }) => {
    const ws = await workspace(request)
    const { ctx, page, reader } = await openReader(browser, baseURL, ws, PAPERS[2][0], { viewport: { width: 375, height: 800 }, deviceScaleFactor: 2 })
    const last = reader.getByRole('complementary')
    await expect(last.getByText(COMMENT)).toBeVisible()
    const [paper, above] = [await reader.locator('.bb-paper').first().boundingBox(), await last.boundingBox()]
    expect(above.y).toBeLessThan(paper.y)
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375)
    if (process.env.LAST_COMMENT_SHOTS) await reader.screenshot({ path: `${process.env.LAST_COMMENT_SHOTS}/phone.png` })
    await ctx.close()
  })

  test("a student's first paper looks as it always did, and a failed lookup never blocks marking", async ({ browser, request, baseURL }) => {
    const ws = await workspace(request)
    const first = await openReader(browser, baseURL, ws, PAPERS[0][0])
    await expect(first.reader.getByRole('complementary')).toHaveCount(0)
    await expect(first.reader.getByText(/same school year/)).toHaveCount(0)
    await first.page.route('**/bluebook/submissions/*/earlier', r => r.fulfill({ status: 500, body: 'no' }))
    await first.page.getByRole('button', { name: 'Hide', exact: true }).click()
    await first.page.getByRole('button', { name: 'Read & mark' }).click()
    await expect(first.reader.getByText('This student’s earlier comments could not be loaded.')).toBeVisible()
    await expect(first.page.getByRole('button', { name: 'Save mark and feedback' })).toBeEnabled()
    // A lookup that never answers does not hold the reader up either.
    await first.page.unroute('**/bluebook/submissions/*/earlier')
    await first.page.route('**/bluebook/submissions/*/earlier', () => {})
    await first.page.getByRole('button', { name: 'Hide', exact: true }).click()
    await first.page.getByRole('button', { name: 'Read & mark' }).click()
    await expect(first.page.getByRole('button', { name: 'Save mark and feedback' })).toBeEnabled({ timeout: 8_000 })
    await first.ctx.close()
  })
})

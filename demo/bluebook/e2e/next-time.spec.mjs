/**
 * next-time.spec.mjs: one goal from a teacher's comment, through the real
 * screens: set, met before the next paper, shown by the student, answered.
 * Fictional student and writing. NEXT_TIME_SHOTS=<folder> also saves pictures.
 */

import { test, expect } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import { createCourse, provisionTenantWithStaff, staffStorageState } from './fixtures/api-setup.mjs'

const GOAL = 'Put a line from the text after each claim.'
const QUOTED = 'She says he should “look like the innocent flower, but be the serpent under it.”'
const MACBETH = `Lady Macbeth is partly to blame, but Macbeth is the one who chooses.\n\nAt the start she pushes him. ${QUOTED} This shows that she is planning how he should lie before he has decided to do anything.\n\nBut Macbeth already had the idea. When the witches speak to him he starts thinking about murder on his own.`

const shots = process.env.NEXT_TIME_SHOTS
// As in a11y.spec.mjs: measure and picture the page once it has faded in.
async function settle(page) {
  await page.waitForLoadState('networkidle')
  await page.waitForFunction(() => document.getAnimations()
    .filter((a) => a.effect?.getComputedTiming?.().iterations !== Infinity)
    .every((a) => a.playState === 'finished'))
}

const shot = async (page, name) => {
  if (!shots) return
  await settle(page)
  await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true })
}
async function clean(page) {
  await settle(page)
  const found = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze()
  expect(found.violations, JSON.stringify(found.violations, null, 2)).toEqual([])
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0)
}

async function workspace(request) {
  const id = `${process.pid}-${Date.now()}-${Math.floor(Math.random() * 1e6)}`
  const email = `next-${id}@e2e.test`
  const { tenant, staff } = await provisionTenantWithStaff(request)
  const teacher = { Authorization: `Bearer ${staff.token}` }
  const course = await createCourse(request, staff.token, { name: `English ${id}` })
  const added = await request.post(`/bluebook/courses/${encodeURIComponent(course.id)}/students`, {
    headers: teacher, data: { students: [{ email, name: 'Sample Student' }] },
  })
  const invite = new URL((await added.json()).students[0].invite_path, 'http://x').searchParams.get('invite')
  const student = await (await request.post('/auth/invite/redeem', { data: { token: invite, password: 'e2e-passw0rd!' } })).json()
  const exam = async title => (await (await request.post('/bluebook/exams', {
    headers: teacher, data: { title, course: course.code, course_id: course.id, duration: 30, status: 'ACTIVE', prompt: 'Who is to blame?' },
  })).json()).id
  const first = await exam('Who changes Scrooge?')
  const sealed = await request.post('/bluebook/submissions', {
    headers: { Authorization: `Bearer ${student.token}` },
    data: { exam_id: first, student_id: student.student_id, word_count: 14, time_min: 25, text: 'I think the last ghost changes Scrooge the most, because it frightens him.' },
  })
  expect(sealed.status(), await sealed.text()).toBe(201)
  return { tenant, staff, teacher, email, exam, first }
}

async function reader(browser, baseURL, ws, title, options) {
  const ctx = await browser.newContext({
    deviceScaleFactor: 2, viewport: { width: 1280, height: 900 }, ...options,
    storageState: staffStorageState(baseURL, { token: ws.staff.token, role: 'professor', tenant_id: ws.tenant.tenant_id }),
  })
  const page = await ctx.newPage()
    page.setDefaultTimeout(8_000)
  await page.addInitScript(() => localStorage.setItem('original_products', JSON.stringify(['bluebook'])))
  await page.goto('/bluebook/')
  await page.getByRole('button', { name: 'Collections' }).first().click()
  await page.getByRole('button', { name: title }).click()
  await page.getByRole('button', { name: 'Read & mark' }).click()
  await expect(page.locator('.bb-paper').first()).toBeVisible()
  return { ctx, page }
}

for (const [size, options] of [
  ['laptop', {}],
  ['phone', { viewport: { width: 375, height: 800 } }],
]) {
  test(`a goal goes round the whole loop (${size})`, async ({ browser, request, baseURL }) => {
    test.setTimeout(60_000)
    const ws = await workspace(request)

    // The teacher leaves one goal with the mark.
    const t1 = await reader(browser, baseURL, ws, 'Who changes Scrooge?', options)
    await t1.page.getByLabel('Feedback for the student (optional)').fill('You make three claims but quote the book only once.')
    await t1.page.getByLabel('One thing for next time (optional)').fill(GOAL)
    await t1.page.getByRole('button', { name: 'Save mark and feedback' }).click()
    await expect(t1.page.locator('.bb-reader .bb-notice')).toBeVisible()
    await shot(t1.page, `1-teacher-sets-${size}`)
    await t1.ctx.close()
    await request.post(`/bluebook/exams/${encodeURIComponent(ws.first)}/release`, { headers: ws.teacher })
    await ws.exam('Is Lady Macbeth to blame?')

    // The student meets it before the clock starts.
    const ctx = await browser.newContext({ deviceScaleFactor: 2, viewport: { width: 1280, height: 900 }, ...options })
    const page = await ctx.newPage()
    page.setDefaultTimeout(8_000)
    await page.goto('/bluebook/')
    await page.getByRole('button', { name: 'Sign in', exact: true }).first().click()
    await page.locator('#bbLoginEmail').fill(ws.email)
    await page.locator('#bbLoginPass').fill('e2e-passw0rd!')
    await page.getByRole('button', { name: 'Sign in', exact: true }).last().click()
    await expect(page.getByRole('heading', { name: 'What you’ve worked on this year' })).toBeVisible()
    await page.getByRole('button', { name: 'Open', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Try this one thing today' })).toBeVisible()
    await expect(page.getByText(GOAL)).toBeVisible()
    await shot(page, `2-student-before-${size}`)
    await clean(page)
    await page.getByRole('button', { name: 'Begin writing' }).click()
    await page.locator('textarea').first().fill(MACBETH)
    await page.getByRole('button', { name: 'Seal & Submit' }).click()
    await page.getByRole('button', { name: 'Seal and submit', exact: true }).click()

    // And after sealing, points at the sentence.
    await page.getByRole('button', { name: 'Show where you tried it' }).click()
    await page.getByRole('button', { name: 'Show where you tried it' }).click()
    await shot(page, `3-student-chooses-${size}`)
    await clean(page)
    await page.getByRole('button', { name: QUOTED }).click()
    await expect(page.locator('.bb-chosen')).toHaveText(QUOTED)
    await shot(page, `4-student-chosen-${size}`)

    // The teacher sees it in place, answers, and asks again.
    const t2 = await reader(browser, baseURL, ws, 'Is Lady Macbeth to blame?', options)
    await expect(t2.page.locator('.bb-paper mark')).toHaveText(QUOTED)
    const partly = t2.page.getByRole('button', { name: 'Partly' })
    await partly.click()
    await expect(partly).toHaveAttribute('aria-pressed', 'true')
    if (shots) await t2.page.locator('.bb-with-last').evaluate(el => { el.scrollIntoView(); el.closest('.bb-reader').scrollIntoView() })
    await shot(t2.page, `5-teacher-answers-${size}`)
    await t2.page.getByRole('button', { name: 'Ask for the same thing next time' }).click()
    await expect(t2.page.getByLabel('One thing for next time (optional)')).toHaveValue(GOAL)
    await clean(t2.page)
    await t2.ctx.close()

    // Closed once answered, and the answer itself waits for release.
    await page.reload()
    await page.getByRole('button', { name: 'Read →' }).first().click()
    await expect(page.getByRole('heading', { name: 'Your one thing to try' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Choose another sentence' })).toHaveCount(0)
    await expect(page.getByText('Your teacher said')).toHaveCount(0)
    await ctx.close()
  })
}

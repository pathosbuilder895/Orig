/**
 * follow-up.spec.mjs: /bluebook/#followup, the short in-class follow-up Original links to.
 * It opens New collection filled in, saves like any collection, and never touches a
 * collection the teacher had already started.
 */
import { test, isolatedTest, expect } from './fixtures/tenancy.mjs'
import { staffStorageState } from './fixtures/api-setup.mjs'
import { seedPastPapers, analyse } from './fixtures/evidence-papers.mjs'

test.describe('Follow-up in class', () => {
  test('opens filled in, keeps an unsent collection apart, and saves', async ({ staffPage }) => {
    await staffPage.goto('/bluebook/#dashboard')
    await staffPage.getByRole('button', { name: /New collection/ }).first().click()
    await staffPage.locator('#neTitle').fill('My half-written exam')

    await staffPage.evaluate(() => { window.location.hash = '#followup' })
    await expect(staffPage.getByRole('heading', { name: 'New Follow-up' })).toBeVisible()
    await expect(staffPage.locator('#neTitle')).toHaveValue('Follow-up on your last paper')
    await expect(staffPage.locator('#neDuration')).toHaveValue('15')
    await expect(staffPage.locator('textarea[id^="nePrompt"]')).toHaveCount(3)
    await expect(staffPage.getByTestId('follow-up-tips')).toContainText('whole class')
    await expect(staffPage.getByTestId('draft-restored')).toHaveCount(0)

    if (process.env.SHOTS) {
      for (const [n, w, h] of [['laptop', 1366, 900], ['phone', 390, 844]]) {
        await staffPage.setViewportSize({ width: w, height: h })
        await staffPage.screenshot({ path: `${process.env.SHOTS}/followup-${n}.png`, fullPage: true })
      }
      await staffPage.setViewportSize({ width: 1366, height: 900 })
    }

    const saved = staffPage.waitForResponse(r => r.url().endsWith('/bluebook/exams') && r.request().method() === 'POST')
    await staffPage.getByRole('button', { name: /draft/i }).click()
    const body = await (await saved).json()
    expect(body.title).toBe('Follow-up on your last paper')
    expect(body.status).toBe('DRAFT')

    // The plain form is plain again, with the earlier work still in it.
    await expect(staffPage.getByRole('button', { name: /New collection/ }).first()).toBeVisible()
    await staffPage.getByRole('button', { name: /New collection/ }).first().click()
    await expect(staffPage.getByRole('heading', { name: 'New Collection' })).toBeVisible()
    await expect(staffPage.locator('#neTitle')).toHaveValue('My half-written exam')
  })
})

test.describe('what "reads like them" cannot rule out @evidence-on', () => {
  // The answer is set here, not by the engine, so the wording under each one is what is tested.
  for (const [verdict, reading] of [['consistent', 'like'], ['different', 'less_like']]) {
    isolatedTest(`a paper that reads ${verdict} @evidence-on`, async ({ browser, request, testTenant }) => {
      isolatedTest.setTimeout(120_000)
      const { staff, student, baseURL } = testTenant
      await seedPastPapers(request, student, staff)
      const context = await browser.newContext({ storageState: staffStorageState(baseURL, staff) })
      const page = await context.newPage()
      await page.route('**/score', async route => {
        const res = await route.fetch()
        const body = await res.json()
        body.preliminary.verdict = verdict
        body.preliminary.verdict_words = verdict === 'consistent' ? 'Consistent with their past work' : 'Different from their past work'
        body.evidence.class_reading = { status: 'ready', reading, classmates: 24, same_assignment_used: 0, views: [], summary: 'Set against the class.', note: 'Testing phase.' }
        await route.fulfill({ response: res, json: body })
      })
      await analyse(page, student.student_id)
      const limit = page.locator('#ess-limit')
      if (verdict === 'consistent') {
        await expect(limit).toContainText('can write like them')
        await expect(limit.getByRole('link')).toHaveAttribute('href', '/bluebook/#followup')
      } else {
        await expect(limit).toBeHidden()
      }
      if (process.env.SHOTS) {
        if (verdict === 'different') await page.locator('[data-qc="unsure"]').click()
        for (const [n, w, h] of [['laptop', 1366, 900], ['phone', 390, 844]]) {
          await page.setViewportSize({ width: w, height: h })
          await page.locator('#essentials').screenshot({ path: `${process.env.SHOTS}/${verdict}-${n}.png` })
        }
      }
      await page.goto('/original/evidence.html')
      await expect(page.locator('#cr-summary')).toBeVisible({ timeout: 15_000 })
      await expect(page.locator('#cr-limit')).toHaveCount(reading === 'like' ? 1 : 0)
      await context.close()
    })
  }
})

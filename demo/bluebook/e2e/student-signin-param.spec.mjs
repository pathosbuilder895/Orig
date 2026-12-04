/**
 * student-signin-param.spec.mjs: ?student=1 or ?as=student suppresses
 * the teacher redirect, allowing students to reach sign-in even when a
 * teacher session is present in localStorage (2026-12).
 *
 * Before this fix, a browser holding a teacher's session could never reach
 * the student sign-in screen at /bluebook/ — the redirect in staffOriginalHome
 * (deep-link.jsx) would send them to /original/ first. The ?student=1
 * parameter explicitly suppresses that redirect.
 */

import { test, expect } from './fixtures/tenancy.mjs'
import { studentLogin } from './fixtures/api-setup.mjs'

// The password studentLogin sets when it redeems the student's invite.
const SPASS = 'e2e-student-pass-1'

test.describe('Student sign-in parameter', () => {
  test('?student=1 suppresses the redirect, showing sign-in even with a teacher session', async ({ staffPage }) => {
    // staffPage already has a signed-in teacher session. Without ?student=1,
    // /bluebook/ would redirect to /original/. With ?student=1, it shows sign-in.
    await staffPage.goto('/bluebook/?student=1')
    await expect(staffPage.getByPlaceholder('you@school.edu')).toBeVisible({ timeout: 10_000 })
    await expect(staffPage.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible()
    // Should NOT have redirected to Original
    expect(new URL(staffPage.url()).pathname).toBe('/bluebook/')
  })

  test('?as=student also suppresses the redirect', async ({ staffPage }) => {
    await staffPage.goto('/bluebook/?as=student')
    await expect(staffPage.getByPlaceholder('you@school.edu')).toBeVisible({ timeout: 10_000 })
    await expect(staffPage.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible()
    expect(new URL(staffPage.url()).pathname).toBe('/bluebook/')
  })

  test('without the parameter, teacher at /bluebook/ still redirects to Original as before', async ({ staffPage }) => {
    await staffPage.goto('/bluebook/')
    await expect(staffPage).toHaveURL(/\/original\/(index\.html)?$/, { timeout: 10_000 })
  })

  test('the sign-in screen shows a "Signing in as a student?" link', async ({ page }) => {
    await page.goto('/bluebook/')
    await page.getByRole('button', { name: 'Sign in' }).first().click()
    const link = page.getByTestId('student-signin-link')
    await expect(link).toBeVisible({ timeout: 10_000 })
    await expect(link).toHaveAttribute('href', '/bluebook/?student=1')
  })

  test('a student account still reaches their home even with ?student=1', async ({ browser, workerTenant }) => {
    const { student, baseURL } = workerTenant
    const context = await browser.newContext({
      storageState: {
        cookies: [],
        origins: [{
          origin: baseURL,
          localStorage: [
            { name: 'original_session_token', value: student.token },
            { name: 'original_student_id', value: student.student_id },
            { name: 'original_tenant', value: student.tenant_id },
            { name: 'original_role', value: 'student' },
          ],
        }],
      },
    })
    const page = await context.newPage()
    await page.goto('/bluebook/?student=1')
    // A student account goes to student-home, not sign-in
    await expect(page.getByRole('heading', { name: 'Collections', exact: true })).toBeVisible({ timeout: 10_000 })
    await expect(page.getByRole('heading', { name: 'My submissions' })).toBeVisible()
    await context.close()
  })

  test('#dashboard with ?student=1 stays in Collections and shows sign-in', async ({ staffPage }) => {
    await staffPage.goto('/bluebook/?student=1#dashboard')
    // The hash prevents the redirect (existing behavior), and ?student=1 reinforces it
    await expect(staffPage.getByPlaceholder('you@school.edu')).toBeVisible({ timeout: 10_000 })
    await expect(staffPage.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible()
    expect(new URL(staffPage.url()).pathname).toBe('/bluebook/')
  })

  test('after a student signs in with ?student=1, a stale teacher token does not redirect them', async ({ page, request, workerTenant }) => {
    // A student of this workspace who signs in here by the form (a fresh one,
    // so the worker's shared student keeps its own session).
    const student = await studentLogin(request, { staffToken: workerTenant.staff.token })
    // Simulate: this browser still holds a teacher's session. Set it once
    // (not with addInitScript, which would put it back on every load and
    // overwrite the student's sign-in), then reload.
    await page.goto('/bluebook/?student=1')
    await page.evaluate(({ token, role }) => {
      localStorage.setItem('original_principal_token', token)
      localStorage.setItem('original_role', role)
    }, { token: workerTenant.staff.token, role: 'professor' })

    await page.goto('/bluebook/?student=1')
    await expect(page.getByPlaceholder('you@school.edu')).toBeVisible({ timeout: 10_000 })

    // Sign in as student
    await page.getByPlaceholder('you@school.edu').fill(student.email)
    await page.getByPlaceholder('••••••••••').fill(SPASS)
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()

    // Should go to student home, not be redirected
    await expect(page.getByRole('heading', { name: 'Collections', exact: true })).toBeVisible({ timeout: 10_000 })
    await expect(page.getByRole('heading', { name: 'My submissions' })).toBeVisible()
  })
})

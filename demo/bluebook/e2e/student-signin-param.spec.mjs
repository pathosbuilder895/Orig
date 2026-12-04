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
import { COLLECTIONS_HOME } from './fixtures/api-setup.mjs'

test.describe('Student sign-in parameter', () => {
  test('?student=1 suppresses the redirect, showing sign-in even with a teacher session', async ({ staffPage }) => {
    // staffPage already has a signed-in teacher session. Without ?student=1,
    // /bluebook/ would redirect to /original/. With ?student=1, it shows sign-in.
    await staffPage.goto('/bluebook/?student=1')
    await expect(staffPage.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible({ timeout: 10_000 })
    await expect(staffPage.getByPlaceholder('you@school.edu')).toBeVisible()
    // Should NOT have redirected to Original
    expect(new URL(staffPage.url()).pathname).toBe('/bluebook/')
  })

  test('?as=student also suppresses the redirect', async ({ staffPage }) => {
    await staffPage.goto('/bluebook/?as=student')
    await expect(staffPage.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible({ timeout: 10_000 })
    await expect(staffPage.getByPlaceholder('you@school.edu')).toBeVisible()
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
    await expect(staffPage.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible({ timeout: 10_000 })
    expect(new URL(staffPage.url()).pathname).toBe('/bluebook/')
  })

  test('after a student signs in with ?student=1, a stale teacher token does not redirect them', async ({ page, workerTenant }) => {
    // Simulate: browser has a teacher token but we're signing in as a student
    // addInitScript passes one argument to the page function, so both values
    // travel in one object.
    await page.addInitScript(({ staffToken, staffRole }) => {
      localStorage.setItem('original_principal_token', staffToken)
      localStorage.setItem('original_role', staffRole)
    }, { staffToken: workerTenant.staff.token, staffRole: 'professor' })
    
    await page.goto('/bluebook/?student=1')
    await expect(page.getByPlaceholder('you@school.edu')).toBeVisible({ timeout: 10_000 })
    
    // Sign in as student
    await page.getByPlaceholder('you@school.edu').fill(workerTenant.student.email)
    await page.getByPlaceholder('••••••••••').fill(workerTenant.student.password)
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()
    
    // Should go to student home, not be redirected
    await expect(page.getByRole('heading', { name: 'Collections', exact: true })).toBeVisible({ timeout: 10_000 })
    await expect(page.getByRole('heading', { name: 'My submissions' })).toBeVisible()
  })
})

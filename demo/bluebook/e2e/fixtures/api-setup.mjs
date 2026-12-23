/**
 * fixtures/api-setup.mjs — API-driven test data provisioning (WS-9 Stage 0.1).
 *
 * Creates tenant/staff/student/course/exam via the same REST endpoints
 * `original/api.py` exposes, so a spec no longer has to lean on the shared
 * demo seed. This is what makes per-worker tenancy isolation (Stage 0.2,
 * see fixtures/tenancy.mjs) possible: each worker calls these to build its
 * own tenant instead of racing other workers over one global seed.
 *
 * Auth model (see original/principal.py): staff/operator identities carry a
 * signed principal token minted by POST /auth/login and sent back as
 * `Authorization: Bearer <token>`; students carry a session token from
 * POST /auth/invite/redeem (see studentLogin). Neither is a cookie — see
 * docs/phase3-httpOnly-cookie-auth.md's own banner disclaiming itself as
 * the live auth path.
 */

/**
 * The Collections dashboard, named on purpose. A signed-in teacher whose
 * workspace has Original who opens the bare /bluebook/ address is sent to
 * Original (staffOriginalHome in demo/bluebook/deep-link.jsx); a spec that
 * means to exercise Collections opens it here instead, the way Original's own
 * links into Collections carry a hash.
 */
export const COLLECTIONS_HOME = '/bluebook/#dashboard'

let _uniqueCounter = 0
function unique(prefix) {
  _uniqueCounter += 1
  return `${prefix}-${process.pid}-${Date.now()}-${_uniqueCounter}`
}

async function okJson(res, label) {
  if (!res.ok()) {
    throw new Error(`${label} failed: ${res.status()} ${await res.text()}`)
  }
  return res.json()
}

export async function createTenant(request, { tenantId, name, environment = 'pilot', authToken } = {}) {
  const id = tenantId || unique('e2e-tenant')
  // /tenants is staff-only-gated once ORIGINAL_ENV=pilot (tenant_isolation
  // middleware, original/api.py _STAFF_ONLY_EXACT) — which is exactly the env
  // CI boots the server with. An authenticated (non-demo) principal token is
  // required there; anonymous only works locally against ORIGINAL_ENV=demo.
  const headers = authToken ? { Authorization: `Bearer ${authToken}` } : undefined
  const res = await request.post('/tenants', {
    headers,
    // On a real deploy a new tenant is Bluebook-only unless Original is named;
    // these specs' fixtures call Original routes (baselines, scoring).
    data: { tenant_id: id, name: name || id, environment, products: ['bluebook', 'original'] },
  })
  return okJson(res, `createTenant(${id})`)
}

export async function registerStaff(request, {
  tenantId, role = 'professor', email, password = 'e2e-test-pass-1', name = 'E2E Staff',
} = {}) {
  const staffEmail = email || `${unique('staff')}@e2e.test`
  // POST /auth/register is unconditionally guarded on a real deploy (T-64:
  // force=_IS_REAL_DEPLOY, original/routers/auth.py) — CI boots the server
  // with ORIGINAL_ENV=pilot, so this header is required here exactly as it
  // would be against a real pilot deploy. MAINTENANCE_TOKEN must be set on
  // this test process to the same value the server was started with (see
  // the workflow's "Run Playwright E2E tests" step).
  const headers = process.env.MAINTENANCE_TOKEN
    ? { 'X-Guard-Token': process.env.MAINTENANCE_TOKEN }
    : undefined
  const res = await request.post('/auth/register', {
    headers,
    data: { email: staffEmail, password, role, tenant_id: tenantId, name },
  })
  const body = await okJson(res, `registerStaff(${staffEmail})`)
  return { email: staffEmail, password, ...body }
}

export async function staffLogin(request, { email, password }) {
  const res = await request.post('/auth/login', { data: { email, password } })
  return okJson(res, `staffLogin(${email})`)
}

/**
 * Register + log in one call — the common path fixtures want. Keeps
 * email/password on the returned object (the login response alone doesn't
 * carry the password) so callers can re-authenticate through the UI, not
 * just via the token.
 */
export async function provisionStaff(request, { tenantId, role = 'professor', name = 'E2E Staff' } = {}) {
  const { email, password } = await registerStaff(request, { tenantId, role, name })
  const session = await staffLogin(request, { email, password })
  return { ...session, email, password }
}

/**
 * A signed-in student in the staff member's tenant, provisioned the way a
 * real one is: the teacher adds them to a course (which creates the account
 * and returns a one-time invite link), then the student redeems it with a
 * password. The passwordless POST /student-auth/login this used to call is
 * 404 on a real deploy — CI runs ORIGINAL_ENV=pilot — because it let anyone
 * sign in as any student by email.
 *
 * `institution` is accepted for call-site compatibility and ignored: the
 * student always lands in the staff token's tenant.
 */
export async function studentLogin(request, { staffToken, email, name } = {}) {
  if (!staffToken) throw new Error('studentLogin needs a staffToken (the teacher adds the student)')
  const studentEmail = email || `${unique('student')}@e2e.test`
  const course = await createCourse(request, staffToken, { name: unique('Roster') })
  const added = await okJson(
    await request.post(`/bluebook/courses/${encodeURIComponent(course.id)}/students`, {
      headers: { Authorization: `Bearer ${staffToken}` },
      data: { students: [{ email: studentEmail, name: name || 'E2E Student' }] },
    }),
    `rosterAdd(${studentEmail})`,
  )
  const row = added.students[0]
  if (!row.invite_path) throw new Error(`rosterAdd(${studentEmail}) returned no invite: ${JSON.stringify(row)}`)
  const token = new URL(row.invite_path, 'http://x').searchParams.get('invite')
  const session = await okJson(
    await request.post('/auth/invite/redeem', { data: { token, password: 'e2e-student-pass-1' } }),
    `inviteRedeem(${studentEmail})`,
  )
  return { ...session, email: studentEmail }
}

/**
 * Seed a verified baseline sample for a student. POST /students/{id}/score
 * 422s with zero authenticated samples (see original/api.py), so scoring
 * (and the manifest/audit trail it writes) only happens once a student has
 * at least one baseline sample on file — this is what a real cold-start
 * student would have from an earlier proctored/verified sitting.
 */
export async function addBaselineFor(request, studentId, studentToken, {
  text = 'A baseline writing sample used to seed this e2e student before scoring.',
  provenance = 'verified', assignment = 'E2E baseline seed', submittedAt = '',
} = {}) {
  const res = await request.post(`/students/${encodeURIComponent(studentId)}/baseline`, {
    headers: { Authorization: `Bearer ${studentToken}` },
    data: { text, provenance, assignment, ...(submittedAt ? { submitted_at: submittedAt } : {}) },
  })
  return okJson(res, `addBaselineFor(${studentId})`)
}

const PAPER_WORDS = ('river garden window teacher morning letter silence bridge winter market harbor candle question answer ' +
  'father mother village music summer paper number story shadow kitchen engine station forest stranger promise memory ' +
  'hunger captain island mirror thunder patient quiet narrow heavy sudden gentle bitter ordinary').split(' ')

/** A paper on `topic`, the same every time and unlike a paper on any other
 *  topic: Original keeps one copy of each paper, so three papers that differ
 *  by a few words are one paper (near_copy_gate.py). */
export function studentPaper(topic, words = 130) {
  let seed = [...topic].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7)
  const pick = () => { seed = (seed * 1103515245 + 12345) >>> 0; return PAPER_WORDS[(seed >>> 16) % PAPER_WORDS.length] }
  const out = [`I have been thinking about ${topic} for a long time.`]
  for (let n = 0; n < words; n += 11) out.push(`The ${Array.from({ length: 9 }, pick).join(' ')} again.`)
  return out.join(' ')
}

export async function createCourse(request, staffToken, { name, code, term = 'E2E' } = {}) {
  const courseName = name || unique('Course')
  const res = await request.post('/bluebook/courses', {
    headers: { Authorization: `Bearer ${staffToken}` },
    data: { name: courseName, code: code || courseName.slice(0, 20), term },
  })
  return okJson(res, `createCourse(${courseName})`)
}

export async function createExam(request, staffToken, {
  title, course, duration = 90, minWords = 12, maxWords = null, prompt = '', status = 'ACTIVE',
} = {}) {
  const examTitle = title || unique('Exam')
  const res = await request.post('/bluebook/exams', {
    headers: { Authorization: `Bearer ${staffToken}` },
    data: { title: examTitle, course, duration, minWords, maxWords, prompt, status },
  })
  return okJson(res, `createExam(${examTitle})`)
}

/**
 * One call: a fresh tenant + a staff login for it.
 *
 * Order matters: /auth/register has no FK check on tenant_id (it'll happily
 * create a user for a tenant that doesn't exist yet), so register+login the
 * staff user first, then use their token to authenticate the tenant-creation
 * call itself — the only order that satisfies the staff-only gate on
 * /tenants under ORIGINAL_ENV=pilot (see createTenant above).
 */
export async function provisionTenantWithStaff(request, { role = 'professor' } = {}) {
  const tenantId = unique('e2e-tenant')
  const staff = await provisionStaff(request, { tenantId, role })
  const tenant = await createTenant(request, { tenantId, authToken: staff.token })
  return { tenant, staff }
}

/** localStorage shape the React app reads for an authenticated staff/operator session — see demo/bluebook/components.jsx. */
export function staffStorageState(baseURL, { token, role, tenant_id }) {
  return {
    cookies: [],
    origins: [{
      origin: baseURL,
      localStorage: [
        { name: 'original_principal_token', value: token },
        { name: 'original_role', value: role },
        { name: 'original_tenant', value: tenant_id },
      ],
    }],
  }
}

/** localStorage shape the React app reads for an authenticated student session — see demo/bluebook/Exam.jsx. */
export function studentStorageState(baseURL, { token, student_id, tenant_id }) {
  return {
    cookies: [],
    origins: [{
      origin: baseURL,
      localStorage: [
        { name: 'original_session_token', value: token },
        { name: 'original_student_id', value: student_id },
        { name: 'original_tenant', value: tenant_id },
      ],
    }],
  }
}

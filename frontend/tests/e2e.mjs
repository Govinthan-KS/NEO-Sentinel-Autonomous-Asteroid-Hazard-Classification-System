import assert from 'node:assert/strict';
import { readdir, readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(__dirname, '..');

// Run against the built production bundle (`vite preview`) built with:
// VITE_SUPABASE_URL=https://phase1-test.supabase.co,
// VITE_SUPABASE_ANON_KEY=test-only-anon-key, VITE_API_BASE_URL=http://localhost:7860.
const app = process.env.PHASE1_BROWSER_URL || 'http://127.0.0.1:4173';
const STORAGE_KEY = 'sb-phase1-test-auth-token';

const SESSION_A = {
  access_token: 'test-token-account-a-v1',
  refresh_token: 'test-refresh-account-a',
  token_type: 'bearer',
  expires_in: 3600,
  expires_at: Math.floor(Date.now() / 1000) + 3600,
  user: {
    id: '11111111-1111-4111-8111-111111111111',
    email: 'account-a@example.test',
    last_sign_in_at: '2026-12-27T06:00:00Z',
    user_metadata: { full_name: 'Account Alpha' },
  },
};

const SESSION_A_REFRESHED = {
  ...SESSION_A,
  access_token: 'test-token-account-a-v2',
};

const SESSION_B = {
  access_token: 'test-token-account-b',
  refresh_token: 'test-refresh-account-b',
  token_type: 'bearer',
  expires_in: 3600,
  expires_at: Math.floor(Date.now() / 1000) + 3600,
  user: {
    id: '22222222-2222-4222-8222-222222222222',
    email: 'account-b@example.test',
    last_sign_in_at: '2026-12-27T06:05:00Z',
    user_metadata: { full_name: 'Account Beta' },
  },
};

const browser = await chromium.launch();
try {
  // =========================================================================
  // 1. RadarSweep cold-load, visibility transition, remount & reduced-motion,
  //    plus guest protection of BOTH /dashboard and /predict
  // =========================================================================
  const guestCtx = await browser.newContext({ reducedMotion: 'no-preference' });
  const guest = await guestCtx.newPage();
  const guestErrors = [];
  guest.on('pageerror', (err) => guestErrors.push(String(err)));
  let guestDashboardCalls = 0;

  await mockApi(guest, {
    onAnyDashboardCall: () => { guestDashboardCalls++; },
  });

  await guest.goto(app + '/', { waitUntil: 'networkidle' });
  await guest.getByRole('heading', { name: /Real-time PHA classification/i }).waitFor();
  const homeDiag = await guest.evaluate(() => {
    const root = document.getElementById('root');
    const wrapper = root?.querySelector(':scope > div');
    return {
      rootLen: root?.innerHTML?.length || 0,
      opacity: wrapper ? getComputedStyle(wrapper).opacity : null,
    };
  });
  assert.ok(homeDiag.rootLen > 1000, 'Expected mounted React root on /');
  assert.equal(homeDiag.opacity, '1', 'Expected initial / route visible at opacity 1');

  // Verify RadarSweep rotates smoothly on cold load across multiple frames
  const readRadarTransform = () =>
    guest.getByTestId('radar-sweep-beam').evaluate((el) => getComputedStyle(el).transform);
  const coldTransforms = [];
  for (let i = 0; i < 4; i++) {
    coldTransforms.push(await readRadarTransform());
    await guest.waitForTimeout(250);
  }
  assert.ok(
    new Set(coldTransforms).size >= 3,
    `Expected RadarSweep beam to rotate on cold load, got transforms: ${JSON.stringify(coldTransforms)}`
  );

  // Verify RadarSweep continues animating across visibility transition & route remount
  await guest.evaluate(() => {
    Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await guest.waitForTimeout(150);
  await guest.evaluate(() => {
    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  const visT1 = await readRadarTransform();
  await guest.waitForTimeout(350);
  const visT2 = await readRadarTransform();
  assert.notEqual(visT1, visT2, 'Expected RadarSweep to keep rotating after tab visibility return');

  await guest.goto(app + '/about', { waitUntil: 'networkidle' });
  await guest.goto(app + '/', { waitUntil: 'networkidle' });
  const remountT1 = await readRadarTransform();
  await guest.waitForTimeout(350);
  const remountT2 = await readRadarTransform();
  assert.notEqual(remountT1, remountT2, 'Expected RadarSweep to rotate after route remount');

  // Guest visiting /dashboard must be redirected to /login with ZERO dashboard API calls
  await guest.goto(app + '/dashboard');
  await guest.waitForURL('**/login');
  await guest.getByText('Continue with Google', { exact: true }).waitFor();
  assert.equal(guestDashboardCalls, 0, 'Unauthenticated visitor to /dashboard must issue zero dashboard requests');

  // Guest visiting /predict must be redirected to /login and preserve /predict as intended destination
  await guest.goto(app + '/predict');
  await guest.waitForURL('**/login');
  const savedRedirect = await guest.evaluate(() => sessionStorage.getItem('neo_sentinel_post_login_redirect'));
  assert.equal(savedRedirect, '/predict', 'Expected ProtectedRoute to save intended /predict path');

  assert.deepEqual(guestErrors, [], 'Expected zero uncaught page errors in guest session');
  await guestCtx.close();

  // Verify prefers-reduced-motion disables RadarSweep rotation cleanly
  const rmCtx = await browser.newContext({ reducedMotion: 'reduce' });
  const rmPage = await rmCtx.newPage();
  await mockApi(rmPage);
  await rmPage.goto(app + '/', { waitUntil: 'networkidle' });
  const rmT1 = await rmPage.getByTestId('radar-sweep-beam').evaluate((el) => getComputedStyle(el).transform);
  await rmPage.waitForTimeout(450);
  const rmT2 = await rmPage.getByTestId('radar-sweep-beam').evaluate((el) => getComputedStyle(el).transform);
  assert.equal(rmT1, rmT2, 'Expected RadarSweep to stay static under prefers-reduced-motion: reduce');
  await rmCtx.close();
  console.log('PASS 1: RadarSweep animation + reduced-motion + authenticated /dashboard & /predict protection');

  // =========================================================================
  // 2. Intentional OAuth login greeting (once only), intended destination
  //    restoration, duplicate-greeting regression across tab switches/reloads,
  //    first-prediction bounded 401 refresh-retry & SHAP verification
  // =========================================================================
  const oauthCtx = await browser.newContext();
  const oauthPage = await oauthCtx.newPage();
  const oauthErrors = [];
  oauthPage.on('pageerror', (err) => oauthErrors.push(String(err)));

  let activeTokenSession = SESSION_A;
  let refreshCalls = 0;
  let predictAttempts = 0;
  const predictTokens = [];
  let forceFirstPredict401 = true;
  let forcePredict500 = false;
  let predictNonPhaMode = false;

  await mockSupabaseAuth(oauthPage, () => activeTokenSession, () => {
    refreshCalls++;
    activeTokenSession = SESSION_A_REFRESHED;
    return SESSION_A_REFRESHED;
  });

  await mockApi(oauthPage, {
    onPredict: (req) => {
      predictAttempts++;
      predictTokens.push(req.headers().authorization);
      if (forceFirstPredict401) {
        forceFirstPredict401 = false;
        return { status: 401, json: { detail: 'Invalid authentication token.' } };
      }
      if (forcePredict500) {
        return { status: 500, json: { error: 'InternalServerError', message: 'Upstream failure' } };
      }
      if (predictNonPhaMode) {
        return {
          status: 200,
          json: {
            is_hazardous: false,
            confidence: 0.86,
            pha_probability: 0.14,
            is_anomaly: false,
            anomaly_score: 0.182,
            model_alias: 'champion',
            model_version: '18',
            model_run_id: 'sample-run',
            base_value: 0.5,
            output_space: 'probability',
            explanations: [
              { feature_name: 'num__absolute_magnitude_h', feature_value: 24.1, shap_contribution: -0.36 },
              { feature_name: 'num__miss_distance_km', feature_value: 42000000, shap_contribution: 0.0 },
            ],
          },
        };
      }
      return null;
    },
  });

  // Seed intended destination (/predict) + intentional OAuth pending marker + session on /login
  await oauthPage.addInitScript(({ key, session }) => {
    if (!sessionStorage.getItem('oauth_test_seeded')) {
      sessionStorage.setItem('oauth_test_seeded', '1');
      sessionStorage.setItem('neo_sentinel_post_login_redirect', '/predict');
      sessionStorage.setItem(
        'neo_sentinel_oauth_pending',
        JSON.stringify({ nonce: 'e2e-oauth-nonce-1', ts: Date.now() })
      );
      localStorage.setItem(key, JSON.stringify(session));
    }
  }, { key: STORAGE_KEY, session: SESSION_A });

  await oauthPage.goto(app + '/login');
  // Must restore intended /predict destination (not hardcoded /dashboard)
  await oauthPage.waitForURL('**/predict', { timeout: 8000 });
  // Intentional login must greet exactly ONCE
  await oauthPage.getByText('Welcome back!').waitFor({ timeout: 5000 });
  assert.equal(await oauthPage.getByText('Welcome back!').count(), 1, 'Expected exactly one Welcome back greeting on intentional login');

  // First prediction hits stale-token 401 -> refreshes token once -> retries once with new token -> succeeds!
  await oauthPage.getByRole('button', { name: 'Run Prediction' }).click();
  await oauthPage.getByTestId('prediction-outcome').filter({ hasText: 'Predicted PHA' }).waitFor({ timeout: 8000 });
  await oauthPage.getByTestId('shap-additivity-badge').filter({ hasText: 'Additivity verified' }).waitFor();
  assert.equal(refreshCalls, 1, 'Expected single-flight session refresh on confirmed 401');
  assert.equal(predictAttempts, 2, 'Expected exactly one bounded retry after confirmed 401');
  assert.deepEqual(predictTokens, [
    `Bearer ${SESSION_A.access_token}`,
    `Bearer ${SESSION_A_REFRESHED.access_token}`,
  ]);

  // Verify SHAP palette, direction, outer bar-end labels, readable names (no SAFE! or log-odds)
  await oauthPage.waitForTimeout(500);
  const shapText = await oauthPage.getByTestId('shap-bars').innerText();
  assert.match(shapText, /Absolute Magnitude \(H\)/);
  assert.match(shapText, /Miss Distance \(km\)/);
  assert.match(shapText, /Orbiting Body: Earth/);
  assert.doesNotMatch(shapText, /absolute_magnitude_h/);
  assert.doesNotMatch(shapText, /miss_distance_km/);
  assert.equal(await oauthPage.getByText('SAFE!').count(), 0);

  const shapGeom = await oauthPage.evaluate(() => {
    const negBar = document.querySelector('[data-shap-bar-for="absolute_magnitude_h"]');
    const negVal = document.querySelector('[data-shap-value-for="absolute_magnitude_h"]');
    const posBar = document.querySelector('[data-shap-bar-for="miss_distance_km"]');
    const posVal = document.querySelector('[data-shap-value-for="miss_distance_km"]');
    if (!negBar || !negVal || !posBar || !posVal) return null;
    return {
      negDir: negBar.getAttribute('data-shap-direction'),
      posDir: posBar.getAttribute('data-shap-direction'),
      negBg: getComputedStyle(negBar).backgroundColor,
      posBg: getComputedStyle(posBar).backgroundColor,
      negBarRect: negBar.getBoundingClientRect().toJSON(),
      negValRect: negVal.getBoundingClientRect().toJSON(),
      posBarRect: posBar.getBoundingClientRect().toJSON(),
      posValRect: posVal.getBoundingClientRect().toJSON(),
    };
  });
  assert.ok(shapGeom, 'Expected SHAP bars and value labels to render');
  assert.equal(shapGeom.negBg, 'rgb(90, 200, 250)');
  assert.equal(shapGeom.posBg, 'rgb(255, 84, 112)');
  assert.ok(shapGeom.negValRect.right <= shapGeom.negBarRect.left + 2);
  assert.ok(shapGeom.posValRect.left >= shapGeom.posBarRect.right - 2);

  // Verify PHA result card uses red styling & Technical Details is collapsed by default then expands cleanly
  const phaCard = oauthPage.getByTestId('prediction-result-card');
  assert.equal(await phaCard.getAttribute('data-outcome'), 'pha');
  assert.equal(
    await oauthPage.getByTestId('prediction-confidence-gauge').getAttribute('data-gauge-color'),
    'hazard-red'
  );
  assert.equal(await oauthPage.getByTestId('shap-technical-details').count(), 0, 'Technical Details must start collapsed');
  await oauthPage.getByTestId('shap-technical-details-toggle').click();
  await oauthPage.getByTestId('shap-technical-details').waitFor({ timeout: 3000 });
  const techText = await oauthPage.getByTestId('shap-technical-details').innerText();
  assert.match(techText, /Baseline P\(PHA\)/i);
  assert.match(techText, /Sum of Contributions/i);
  assert.match(techText, /Reconstructed P\(PHA\)/i);
  assert.match(techText, /probability/i);

  // Verify Predicted non-PHA restores original lime-green card & green gauge ring while SHAP remains cyan/red
  predictNonPhaMode = true;
  await oauthPage.getByRole('button', { name: 'Run Prediction' }).click();
  await oauthPage.getByTestId('prediction-outcome').filter({ hasText: 'Predicted non-PHA' }).waitFor({ timeout: 8000 });
  const nonPhaCard = oauthPage.getByTestId('prediction-result-card');
  assert.equal(await nonPhaCard.getAttribute('data-outcome'), 'non-pha');
  const nonPhaBg = await nonPhaCard.evaluate((el) => getComputedStyle(el).backgroundColor);
  assert.equal(nonPhaBg, 'rgba(163, 230, 53, 0.07)', `Expected lime-green non-PHA card tint, got ${nonPhaBg}`);
  assert.equal(
    await oauthPage.getByTestId('prediction-confidence-gauge').getAttribute('data-gauge-color'),
    'accent-lime'
  );
  await oauthPage.getByTestId('shap-additivity-badge').filter({ hasText: 'Additivity verified' }).waitFor();
  const nonPhaNegBarColor = await oauthPage.evaluate(() => {
    const bar = document.querySelector('[data-shap-bar-for="absolute_magnitude_h"]');
    return bar ? getComputedStyle(bar).backgroundColor : null;
  });
  assert.equal(nonPhaNegBarColor, 'rgb(90, 200, 250)', 'Negative SHAP bar must remain cyan on non-PHA predictions');
  predictNonPhaMode = false;

  // Verify ambiguous HTTP 500 is NEVER retried automatically
  forcePredict500 = true;
  const attemptsBefore500 = predictAttempts;
  await oauthPage.getByRole('button', { name: 'Run Prediction' }).click();
  await oauthPage.getByText('Prediction Failed').waitFor({ timeout: 8000 });
  assert.equal(predictAttempts, attemptsBefore500 + 1, 'HTTP 500 must NOT be retried automatically');
  forcePredict500 = false;

  // Duplicate greeting regression: reload + multiple tab hide/show transitions must NEVER re-fire Welcome back!
  await oauthPage.reload({ waitUntil: 'networkidle' });
  await oauthPage.waitForTimeout(300);
  assert.equal(await oauthPage.getByText('Welcome back!').count(), 0, 'Page reload must never re-fire Welcome back toast');

  for (let cycle = 0; cycle < 3; cycle++) {
    await oauthPage.evaluate(() => {
      Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
    });
    await oauthPage.waitForTimeout(100);
    await oauthPage.evaluate(() => {
      Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
      window.dispatchEvent(new Event('focus'));
    });
    await oauthPage.waitForTimeout(250);
  }
  assert.equal(
    await oauthPage.getByText('Welcome back!').count(),
    0,
    'Repeated tab visibility / focus transitions must NEVER re-fire Welcome back toast'
  );
  assert.deepEqual(oauthErrors, [], 'Expected zero uncaught page errors in OAuth/predict flow');
  await oauthCtx.close();
  console.log('PASS 2: OAuth destination restore, one-time greeting, tab-switch dedupe, 401 single-retry, SHAP');

  // =========================================================================
  // 3. Authenticated Dashboard (Platform Analytics + Private Prediction Activity),
  //    empty / single-point / multi-point personal chart, stale cache vs unavailable,
  //    independent date windows, CSV/XLSX exports, account switch isolation & logout redirect
  // =========================================================================
  const memberCtx = await browser.newContext();
  const member = await memberCtx.newPage();
  const memberErrors = [];
  member.on('pageerror', (err) => memberErrors.push(String(err)));

  await mockSupabaseAuth(member, () => SESSION_A);
  await member.addInitScript(({ key, session }) => {
    if (!sessionStorage.getItem('member_seeded')) {
      sessionStorage.setItem('member_seeded', '1');
      localStorage.setItem(key, JSON.stringify(session));
    }
  }, { key: STORAGE_KEY, session: SESSION_A });

  const allDashboardAuthHeaders = [];
  const trendQueries = [];
  let releaseDelayedAccountARequest = null;
  let delayNextAccountARecent = false;
  let accountATrendsMode = 'empty'; // test empty -> single -> unavailable!

  await mockApi(member, {
    championStale: true,
    leaderboardFail: true,
    onAnyDashboardCall: (req) => allDashboardAuthHeaders.push(req.headers().authorization),
    onTrendQuery: (url) => trendQueries.push(`${url.pathname}${url.search}`),
    getAccountATrendsMode: () => accountATrendsMode,
    shouldDelayAccountARecent: () => delayNextAccountARecent,
    registerDelayResolver: (resolve) => { releaseDelayedAccountARequest = resolve; },
  });

  await member.goto(app + '/dashboard');
  await member.getByTestId('platform-analytics-section').waitFor();
  await member.getByRole('heading', { name: 'Platform Analytics', exact: true }).waitFor();
  assert.equal(await member.getByText('Public Platform Analytics').count(), 0, 'Expected heading renamed to Platform Analytics');
  await member.getByTestId('private-analytics-section').waitFor();
  await member.getByTestId('public-total-predictions').filter({ hasText: '7,001' }).waitFor();
  await member.getByTestId('private-total-predictions').filter({ hasText: '2' }).waitFor({ timeout: 8000 });

  // Confirm EVERY dashboard request (platform + private) sent Bearer token
  assert.ok(
    allDashboardAuthHeaders.length >= 6 &&
      allDashboardAuthHeaders.every((h) => h === `Bearer ${SESSION_A.access_token}`),
    `Expected all platform and private dashboard requests to carry Bearer token, got ${JSON.stringify(allDashboardAuthHeaders)}`
  );

  // Stale cache vs unavailable presentation
  assert.equal(await member.getByTestId('champion-freshness').getAttribute('data-freshness'), 'stale');
  assert.equal(await member.getByTestId('leaderboard-freshness').getAttribute('data-freshness'), 'unavailable');

  // Empty personal chart state: visible labeled chart SVG frame + explicit empty overlay (NOT unavailable)
  const privateChart = member.getByTestId('private-activity-chart');
  await member.getByTestId('private-activity-chart-empty').waitFor({ timeout: 5000 });
  const emptySvgCount = await privateChart.locator('svg.recharts-surface').count();
  assert.ok(emptySvgCount >= 1, 'Expected labeled chart SVG frame to remain visible in empty state');

  // Single-point overlapping personal chart state (switch window to 90d)
  accountATrendsMode = 'single';
  await privateChart.getByRole('button', { name: '90d', exact: true }).click();
  await privateChart.getByText(/Single-day record/i).waitFor({ timeout: 5000 });
  await privateChart.locator('circle.recharts-dot').first().waitFor({ timeout: 5000 });
  const chartCheck = await privateChart.evaluate((el) => {
    const dots = el.querySelectorAll('circle.recharts-dot');
    const yTicks = Array.from(el.querySelectorAll('.recharts-yAxis-tick-labels text, .recharts-yAxis text'))
      .map((n) => n.textContent?.trim() || '')
      .filter(Boolean);
    return { dotCount: dots.length, yTicks };
  });
  assert.ok(chartCheck.dotCount >= 3, `Expected >=3 visible SVG markers for single-point overlapping series, got ${chartCheck.dotCount}`);
  assert.ok(
    chartCheck.yTicks.length > 0 && chartCheck.yTicks.every((t) => /^\d+$/.test(t)),
    `Expected integer-only Y-axis ticks, got ${JSON.stringify(chartCheck.yTicks)}`
  );

  // Unavailable personal chart state (distinct from empty history!)
  accountATrendsMode = 'unavailable';
  await privateChart.getByRole('button', { name: '7d', exact: true }).click();
  await member.getByTestId('private-activity-chart-unavailable').waitFor({ timeout: 5000 });
  accountATrendsMode = 'single';

  // Independent platform date-range switch
  await member.getByTestId('public-activity-chart').getByRole('button', { name: '7d', exact: true }).click();
  await member.waitForTimeout(200);
  assert.ok(trendQueries.includes('/dashboard/trends?days=7'));
  assert.ok(trendQueries.includes('/dashboard/my/trends?days=90'));

  // Private CSV formula neutralization + XLSX magic bytes
  for (const [type, check] of [
    ['CSV', (bytes) => {
      const text = bytes.toString();
      assert.match(text, /' =PRIVATE-ROW-A/);
      assert.match(text, /Predicted non-PHA/);
    }],
    ['XLSX', (bytes) => assert.equal(bytes.subarray(0, 4).toString('hex'), '504b0304')],
  ]) {
    const historyCard = member.getByTestId('private-history-card');
    await historyCard.getByRole('button', { name: 'Export' }).click();
    const download = member.waitForEvent('download');
    await historyCard.getByRole('button', { name: 'Download .' + type }).click();
    const file = await download;
    assert.equal(file.suggestedFilename(), 'predictions_export.' + type.toLowerCase());
    check(await readFile(await file.path()));
  }

  // Late-response isolation across Account A -> Account B switch
  delayNextAccountARecent = true;
  await member.getByRole('button', { name: 'Refresh Private' }).click();
  await member.waitForTimeout(150);
  delayNextAccountARecent = false;

  await member.evaluate(({ key, sessionA, sessionB }) => {
    localStorage.setItem(key, JSON.stringify(sessionB));
    window.dispatchEvent(new StorageEvent('storage', {
      key,
      oldValue: JSON.stringify(sessionA),
      newValue: JSON.stringify(sessionB),
      storageArea: localStorage,
    }));
  }, { key: STORAGE_KEY, sessionA: SESSION_A, sessionB: SESSION_B });

  await member.getByTestId('private-total-predictions').filter({ hasText: '5' }).waitFor({ timeout: 8000 });
  await member.getByRole('cell', { name: '88.0%' }).waitFor({ timeout: 8000 });

  assert.equal(typeof releaseDelayedAccountARequest, 'function');
  releaseDelayedAccountARequest();
  releaseDelayedAccountARequest = null;
  await member.waitForTimeout(300);

  assert.equal(await member.getByTestId('private-total-predictions').innerText(), '5');
  assert.equal(await member.getByRole('cell', { name: '95.0%' }).count(), 0, 'Late Account A response leaked into Account B!');

  // Logout via Profile -> Sign Out -> accessing /dashboard redirects straight to /login!
  await member.goto(app + '/profile');
  await member.getByRole('button', { name: 'Sign Out' }).click();
  await member.waitForURL('**/login', { timeout: 8000 });
  await member.goto(app + '/dashboard');
  await member.waitForURL('**/login', { timeout: 8000 });
  assert.equal(await member.getByTestId('private-total-predictions').count(), 0);

  assert.deepEqual(memberErrors, [], 'Expected zero uncaught page errors in authenticated dashboard tests');
  await memberCtx.close();
  console.log('PASS 3: authenticated dashboard, empty/single/unavailable chart, exports, isolation & logout redirect');

  // =========================================================================
  // 4. Deployment resilience: vercel.json SPA/asset routing & cache policy,
  //    direct route refresh, stale HTML / missing historical assets (404),
  //    expired-auth blocked JS, visible recovery fallback & recovery reload/reauth
  // =========================================================================
  const vercelCfg = JSON.parse(await readFile(path.join(frontendDir, 'vercel.json'), 'utf8'));
  assert.equal(vercelCfg?.git?.deploymentEnabled?.main, false, 'Vercel Git auto-deploy on main must remain disabled');
  assert.ok(Array.isArray(vercelCfg.rewrites) && vercelCfg.rewrites.length > 0, 'Expected explicit SPA rewrites');
  assert.ok(
    vercelCfg.rewrites.every((r) => r.source !== '/(.*)' && r.source !== '/:path*'),
    'Catch-all rewrite /(.*) must not intercept missing static assets'
  );

  // Convert Vercel :param(regex) sources into standard anchored RegExps for verification
  const compileVercelSource = (src) => {
    const pattern = src
      .replace(/:([A-Za-z0-9_]+)\(([^)]+)\)/g, '($2)')
      .replace(/\//g, '\\/');
    return new RegExp(`^${pattern}$`);
  };
  const rewriteMatchers = vercelCfg.rewrites.map((r) => ({
    re: compileVercelSource(r.source),
    dest: r.destination,
  }));
  const headerMatchers = (vercelCfg.headers || []).map((h) => ({
    re: compileVercelSource(h.source),
    headers: Object.fromEntries((h.headers || []).map((kv) => [kv.key.toLowerCase(), kv.value])),
  }));

  const validSpaRoutes = [
    '/login',
    '/about',
    '/predict',
    '/dashboard',
    '/profile',
    '/privacy',
    '/terms',
    '/license',
    '/contact',
  ];
  for (const routePath of validSpaRoutes) {
    assert.ok(
      rewriteMatchers.some((m) => m.re.test(routePath) && m.dest === '/index.html'),
      `Expected valid SPA route ${routePath} to rewrite to /index.html`
    );
    const htmlCacheHeader = headerMatchers.find((m) => m.re.test(routePath))?.headers['cache-control'] || '';
    assert.match(
      htmlCacheHeader,
      /no-cache.*no-store|no-store.*no-cache/i,
      `Expected no-store/no-cache HTML Cache-Control on ${routePath}, got "${htmlCacheHeader}"`
    );
  }
  for (const rootHtmlPath of ['/', '/index.html']) {
    const rootCacheHeader = headerMatchers.find((m) => m.re.test(rootHtmlPath))?.headers['cache-control'] || '';
    assert.match(rootCacheHeader, /no-store/i, `Expected no-store Cache-Control on ${rootHtmlPath}`);
  }

  const missingStaticPaths = [
    '/assets/index-DYCMJn_9.js',
    '/assets/index-DiyLFuFJ.css',
    '/assets/nonexistent.js',
    '/favicon.ico',
    '/robots.txt',
    '/app.js',
  ];
  for (const assetPath of missingStaticPaths) {
    assert.ok(
      !rewriteMatchers.some((m) => m.re.test(assetPath)),
      `Missing static asset ${assetPath} must NOT rewrite to /index.html`
    );
  }

  // Verify built dist/assets/ files are strictly content-hashed and match immutable caching,
  // while unhashed root assets (e.g., /favicon.svg) do NOT receive immutable caching.
  const builtAssets = await readdir(path.join(frontendDir, 'dist', 'assets'));
  assert.ok(builtAssets.length >= 2, 'Expected built JS and CSS assets under dist/assets');
  for (const fname of builtAssets) {
    assert.match(fname, /-[A-Za-z0-9_-]{8,}\.[a-z0-9]+$/, `Expected content-hashed asset filename, got ${fname}`);
    const cc = headerMatchers.find((m) => m.re.test(`/assets/${fname}`))?.headers['cache-control'] || '';
    assert.match(cc, /immutable/i, `Expected immutable caching for hashed asset /assets/${fname}`);
  }
  for (const unhashedPath of ['/favicon.svg', '/icons.svg', '/assets/unhashed.js']) {
    const cc = headerMatchers.find((m) => m.re.test(unhashedPath))?.headers['cache-control'] || '';
    assert.doesNotMatch(cc, /immutable/i, `Unhashed asset ${unhashedPath} must NOT receive immutable caching`);
  }

  // Direct route navigation & hard refresh must mount cleanly and remove startup-recovery
  const navCtx = await browser.newContext();
  const navPage = await navCtx.newPage();
  const navErrors = [];
  navPage.on('pageerror', (err) => navErrors.push(String(err)));
  await mockApi(navPage);
  for (const directRoute of ['/', '/about', '/login']) {
    await navPage.goto(app + directRoute, { waitUntil: 'networkidle' });
    await navPage.reload({ waitUntil: 'networkidle' });
    assert.equal(
      await navPage.getByTestId('startup-recovery').count(),
      0,
      `Healthy mount on ${directRoute} must remove pre-mount startup-recovery element`
    );
    const bodyTextLen = await navPage.evaluate(() => (document.body.innerText || '').trim().length);
    assert.ok(bodyTextLen > 100, `Expected visible content on refreshed ${directRoute}`);
  }
  assert.deepEqual(navErrors, [], 'Expected zero uncaught page errors on direct navigation and refresh');
  await navCtx.close();

  // Stale HTML referencing historical missing JS/CSS (404) -> visible recovery fallback -> clean manual reload recovery
  const staleCtx = await browser.newContext();
  const stalePage = await staleCtx.newPage();
  await mockApi(stalePage);
  const builtIndexHtml = await readFile(path.join(frontendDir, 'dist', 'index.html'), 'utf8');
  const staleIndexHtml = builtIndexHtml
    .replace(/\/assets\/index-[A-Za-z0-9_-]+\.js/g, '/assets/index-DYCMJn_9.js')
    .replace(/\/assets\/index-[A-Za-z0-9_-]+\.css/g, '/assets/index-DiyLFuFJ.css');

  let serveStaleHtml = true;
  let staleDocRequests = 0;
  await stalePage.route(`${app}/`, async (route) => {
    staleDocRequests++;
    if (serveStaleHtml) {
      await route.fulfill({
        status: 200,
        contentType: 'text/html; charset=utf-8',
        headers: { 'Cache-Control': 'no-cache, no-store, must-revalidate' },
        body: staleIndexHtml,
      });
    } else {
      await route.continue();
    }
  });
  await stalePage.route(`${app}/assets/index-DYCMJn_9.js`, (route) =>
    route.fulfill({ status: 404, contentType: 'text/plain', body: 'Not Found' })
  );
  await stalePage.route(`${app}/assets/index-DiyLFuFJ.css`, (route) =>
    route.fulfill({ status: 404, contentType: 'text/plain', body: 'Not Found' })
  );

  await stalePage.goto(app + '/', { waitUntil: 'domcontentloaded' });
  const recoveryPanel = stalePage.getByTestId('startup-recovery');
  await recoveryPanel.waitFor({ state: 'visible', timeout: 5000 });
  const recoveryText = await recoveryPanel.innerText();
  assert.match(recoveryText, /Application failed to initialize/i);
  assert.match(recoveryText, /Reload/i);
  assert.match(recoveryText, /Re-authenticate|sign in/i);
  assert.doesNotMatch(recoveryText, /eyJ|dpl_|prj_|supabase\.co|hf\.space|Bearer/i, 'Recovery UI must not leak sensitive data');
  const recoveryBox = await recoveryPanel.boundingBox();
  assert.ok(recoveryBox && recoveryBox.width > 200 && recoveryBox.height > 150, 'Recovery fallback must be visibly laid out');

  // Confirm no automatic reload loop occurs while waiting
  const requestsAfterFailure = staleDocRequests;
  await stalePage.waitForTimeout(1200);
  assert.equal(staleDocRequests, requestsAfterFailure, 'Startup recovery must NEVER trigger an automatic reload loop');

  // Recover via user-initiated Reload Page button after fresh HTML is served
  serveStaleHtml = false;
  await stalePage.getByTestId('startup-recovery-reload').click();
  await stalePage.getByRole('heading', { name: /Real-time PHA classification/i }).waitFor({ timeout: 8000 });
  assert.equal(await stalePage.getByTestId('startup-recovery').count(), 0);
  await staleCtx.close();

  // Blocked main JS module (simulating expired Vercel auth 302 CORS block) -> visible fallback -> reauth link recovery
  const blockedCtx = await browser.newContext();
  const blockedPage = await blockedCtx.newPage();
  await mockApi(blockedPage);
  await blockedPage.addInitScript(() => {
    window.__NEO_STARTUP_TIMEOUT_MS = 600;
  });

  let blockJsBundle = true;
  await blockedPage.route(`${app}/assets/*.js`, async (route) => {
    if (blockJsBundle) {
      await route.abort('failed');
    } else {
      await route.continue();
    }
  });

  await blockedPage.goto(app + '/about', { waitUntil: 'domcontentloaded' });
  await blockedPage.getByTestId('startup-recovery').waitFor({ state: 'visible', timeout: 5000 });
  const blockedBox = await blockedPage.getByTestId('startup-recovery').boundingBox();
  assert.ok(blockedBox && blockedBox.width > 200 && blockedBox.height > 150, 'Blocked-JS recovery UI must be visibly rendered');

  // Restore auth/bundle availability and click Return Home & Re-authenticate
  blockJsBundle = false;
  await blockedPage.getByTestId('startup-recovery-reauth').click();
  await blockedPage.waitForURL(`${app}/`, { timeout: 8000 });
  await blockedPage.getByRole('heading', { name: /Real-time PHA classification/i }).waitFor({ timeout: 8000 });
  assert.equal(await blockedPage.getByTestId('startup-recovery').count(), 0);
  await blockedCtx.close();

  console.log('PASS 4: vercel.json SPA/asset/cache policy, missing 404 assets, stale HTML, blocked JS & recovery reload/reauth');
} finally {
  await browser.close();
}

async function mockSupabaseAuth(page, getActiveSession, onRefresh = null) {
  await page.route('https://phase1-test.supabase.co/**', async (route) => {
    const url = new URL(route.request().url());
    const headers = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Headers': '*',
      'Access-Control-Allow-Methods': 'GET, POST, PUT, DELETE, OPTIONS',
    };
    if (route.request().method() === 'OPTIONS') {
      await route.fulfill({ status: 204, headers });
      return;
    }
    if (url.pathname.includes('/logout')) {
      await route.fulfill({ status: 204, headers });
      return;
    }
    if (url.pathname.includes('/token')) {
      const next = onRefresh ? onRefresh() : getActiveSession();
      await route.fulfill({ status: 200, headers, json: next });
      return;
    }
    if (url.pathname.includes('/user')) {
      await route.fulfill({ status: 200, headers, json: getActiveSession().user });
      return;
    }
    await route.fulfill({ status: 200, headers, json: {} });
  });
}

async function mockApi(page, options = {}) {
  const {
    championStale = false,
    leaderboardFail = false,
    onAnyDashboardCall = () => {},
    onTrendQuery = () => {},
    onPredict = null,
    getAccountATrendsMode = () => 'single',
    shouldDelayAccountARecent = () => false,
    registerDelayResolver = () => {},
  } = options;

  await page.route('http://localhost:7860/**', async (route) => {
    const url = new URL(route.request().url());
    const authHeader = route.request().headers().authorization || '';
    const baseHeaders = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Headers': 'Authorization, Content-Type',
      'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
      'Access-Control-Expose-Headers': 'X-Request-ID, X-Telemetry-Stale, X-Telemetry-Updated-At',
    };
    if (route.request().method() === 'OPTIONS') {
      await route.fulfill({ status: 204, headers: baseHeaders });
      return;
    }

    if (url.pathname.startsWith('/dashboard/')) {
      onAnyDashboardCall(route.request());
    }

    if (url.pathname === '/predict') {
      if (onPredict) {
        const override = onPredict(route.request());
        if (override) {
          await route.fulfill({ status: override.status, headers: baseHeaders, json: override.json });
          return;
        }
      }
      await route.fulfill({
        headers: baseHeaders,
        json: {
          is_hazardous: true,
          confidence: 0.74,
          pha_probability: 0.74,
          is_anomaly: false,
          anomaly_score: 0.1245,
          model_alias: 'champion',
          model_version: '18',
          model_run_id: 'sample-run',
          base_value: 0.5,
          output_space: 'probability',
          explanations: [
            { feature_name: 'num__miss_distance_km', feature_value: 4200000, shap_contribution: 0.24 },
            { feature_name: 'num__absolute_magnitude_h', feature_value: 19.8, shap_contribution: -0.18 },
            { feature_name: 'num__estimated_diameter_max_km', feature_value: 0.63, shap_contribution: 0.12 },
            { feature_name: 'num__relative_velocity_kmph', feature_value: 41200, shap_contribution: 0.04 },
            { feature_name: 'num__estimated_diameter_min_km', feature_value: 0.28, shap_contribution: 0.02 },
            { feature_name: 'cat__orbiting_body_Earth', feature_value: 1.0, shap_contribution: 0.0 },
          ],
        },
      });
      return;
    }

    if (url.pathname === '/dashboard/summary') {
      await route.fulfill({
        headers: baseHeaders,
        json: {
          total_predictions: 7001,
          hazard_rate: 0.09,
          anomaly_rate: 0.02,
          current_model_run_id: '6135e4948c8a442f946d6ab656659e1b',
        },
      });
      return;
    }

    if (url.pathname === '/dashboard/trends') {
      onTrendQuery(url);
      await route.fulfill({
        headers: baseHeaders,
        json: [
          { date: '2026-12-19', total: 4, hazardous: 1, anomalies: 0 },
          { date: '2026-12-20', total: 6, hazardous: 2, anomalies: 1 },
          { date: '2026-12-21', total: 3, hazardous: 1, anomalies: 1 },
        ],
      });
      return;
    }

    if (url.pathname === '/dashboard/champion') {
      await route.fulfill({
        headers: {
          ...baseHeaders,
          'X-Telemetry-Stale': String(championStale),
          'X-Telemetry-Updated-At': '2026-12-21T12:00:00Z',
        },
        json: {
          version: '18',
          run_id: '6135e4948c8a442f946d6ab656659e1b',
          run_name: 'RandomForest-v18',
          recall: 1.0,
          f1: 1.0,
          roc_auc: 1.0,
          trained_date: '2026-09-24T00:00:00Z',
          days_since_trained: 88,
          days_since_last_challenge: 1,
        },
      });
      return;
    }

    if (url.pathname === '/dashboard/leaderboard') {
      if (leaderboardFail) {
        await route.fulfill({
          status: 503,
          headers: baseHeaders,
          json: { status: 'degraded', error: 'mlflow_unavailable', message: 'MLflow unavailable' },
        });
      } else {
        await route.fulfill({
          headers: {
            ...baseHeaders,
            'X-Telemetry-Stale': 'false',
            'X-Telemetry-Updated-At': '2026-12-21T12:00:00Z',
          },
          json: [
            {
              run_id: '6135e4948c8a442f946d6ab656659e1b',
              display_name: 'RandomForest-v18',
              recall: 1.0,
              precision: 1.0,
              f1: 1.0,
              roc_auc: 1.0,
              run_date: '2026-09-24 00:00:00',
              is_champion: true,
            },
          ],
        });
      }
      return;
    }

    if (url.pathname === '/dashboard/my/summary') {
      if (authHeader.includes('account-b')) {
        await route.fulfill({
          headers: baseHeaders,
          json: {
            total_predictions: 5,
            predicted_pha_count: 4,
            hazard_rate: 0.8,
            anomaly_count: 1,
            anomaly_rate: 0.2,
            last_prediction_at: '2026-12-21T11:30:00Z',
            current_model_run_id: '6135e4948c8a442f946d6ab656659e1b',
          },
        });
      } else {
        await route.fulfill({
          headers: baseHeaders,
          json: {
            total_predictions: 2,
            predicted_pha_count: 0,
            hazard_rate: 0.0,
            anomaly_count: 2,
            anomaly_rate: 1.0,
            last_prediction_at: '2026-12-21T10:15:00Z',
            current_model_run_id: '6135e4948c8a442f946d6ab656659e1b',
          },
        });
      }
      return;
    }

    if (url.pathname === '/dashboard/my/trends') {
      onTrendQuery(url);
      if (authHeader.includes('account-b')) {
        await route.fulfill({
          headers: baseHeaders,
          json: [{ date: '2026-12-21', total: 5, hazardous: 4, anomalies: 1 }],
        });
      } else {
        const mode = getAccountATrendsMode();
        if (mode === 'unavailable') {
          await route.fulfill({
            status: 503,
            headers: baseHeaders,
            json: { status: 'degraded', error: 'telemetry_unavailable', message: 'DB unavailable' },
          });
          return;
        }
        if (mode === 'empty') {
          await route.fulfill({ headers: baseHeaders, json: [] });
          return;
        }
        await route.fulfill({
          headers: baseHeaders,
          json: [{ date: '2026-12-21', total: 2, hazardous: 2, anomalies: 2 }],
        });
      }
      return;
    }

    if (url.pathname === '/dashboard/recent') {
      if (authHeader.includes('account-a') && shouldDelayAccountARecent()) {
        await new Promise((resolve) => registerDelayResolver(resolve));
      }
      if (authHeader.includes('account-b')) {
        await route.fulfill({
          headers: baseHeaders,
          json: [
            {
              timestamp: '2026-12-21T11:30:00Z',
              orbiting_body: 'Earth',
              absolute_magnitude_h: 18.5,
              estimated_diameter_min_km: 0.5,
              estimated_diameter_max_km: 1.1,
              relative_velocity_kmph: 62000,
              miss_distance_km: 850000,
              is_hazardous: true,
              confidence: 0.88,
              is_anomaly: true,
              anomaly_score: -0.07,
              model_run_id: 'sample-run',
            },
          ],
        });
      } else {
        await route.fulfill({
          headers: baseHeaders,
          json: [
            {
              timestamp: ' =PRIVATE-ROW-A',
              orbiting_body: 'Earth',
              absolute_magnitude_h: 22,
              estimated_diameter_min_km: 0.11,
              estimated_diameter_max_km: 0.3,
              relative_velocity_kmph: 45000,
              miss_distance_km: 200000,
              is_hazardous: false,
              confidence: 0.95,
              is_anomaly: false,
              anomaly_score: 0.11,
              model_run_id: 'sample-run',
            },
          ],
        });
      }
      return;
    }

    if (url.pathname === '/ready') {
      await route.fulfill({ status: 503, headers: baseHeaders, body: 'Starting' });
      return;
    }

    await route.fulfill({ headers: baseHeaders, json: [] });
  });
}

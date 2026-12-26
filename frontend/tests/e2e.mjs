import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { chromium } from 'playwright';

// Run against the built production bundle (`vite preview`) built with:
// VITE_SUPABASE_URL=https://phase1-test.supabase.co,
// VITE_SUPABASE_ANON_KEY=test-only-anon-key, VITE_API_BASE_URL=http://localhost:7860.
const app = process.env.PHASE1_BROWSER_URL || 'http://127.0.0.1:4173';
const STORAGE_KEY = 'sb-phase1-test-auth-token';

const SESSION_A = {
  access_token: 'test-token-account-a',
  refresh_token: 'test-refresh-account-a',
  token_type: 'bearer',
  expires_in: 3600,
  expires_at: Math.floor(Date.now() / 1000) + 3600,
  user: {
    id: '11111111-1111-4111-8111-111111111111',
    email: 'account-a@example.test',
    user_metadata: { full_name: 'Account Alpha' },
  },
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
    user_metadata: { full_name: 'Account Beta' },
  },
};

const browser = await chromium.launch();
try {
  // =========================================================================
  // 1. Guest visibility, unavailable backend resilience, public/private split,
  //    partial MLflow failure & stale-cache presentation
  // =========================================================================
  const guest = await browser.newPage();
  const guestErrors = [];
  guest.on('pageerror', (err) => guestErrors.push(String(err)));
  let guestPrivateCalls = 0;

  await mockApi(guest, {
    championStale: true,
    leaderboardFail: true,
    onPrivateCall: () => { guestPrivateCalls++; },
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

  await guest.goto(app + '/dashboard');
  await guest.getByTestId('public-analytics-section').waitFor();
  await guest.getByTestId('private-analytics-section').waitFor();
  await guest.getByText('7,001', { exact: true }).waitFor();
  await guest.getByText('Sign in to view your private prediction history.').waitFor();

  // Verify stale-cache presentation on Champion vs unavailable presentation on Leaderboard
  const champFreshness = await guest.getByTestId('champion-freshness').getAttribute('data-freshness');
  const lbFreshness = await guest.getByTestId('leaderboard-freshness').getAttribute('data-freshness');
  assert.equal(champFreshness, 'stale', 'Expected Champion freshness badge to show stale cache');
  assert.equal(lbFreshness, 'unavailable', 'Expected Leaderboard freshness badge to show unavailable');
  await guest.getByText(/Stale Cache/i).waitFor();
  await guest.getByText('Model Leaderboard Unavailable').waitFor();
  assert.equal(guestPrivateCalls, 0, 'Guest session must issue zero private dashboard requests');

  await guest.goto(app + '/predict');
  await guest.waitForURL('**/login');
  await guest.getByText('Continue with Google', { exact: true }).waitFor();
  assert.deepEqual(guestErrors, [], 'Expected zero uncaught page errors in guest session');
  await guest.close();
  console.log('PASS 1: guest protection, public/private split, stale cache vs unavailable degradation');

  // =========================================================================
  // 2. Authenticated session restoration (no duplicate Welcome Back toast),
  //    single-point overlapping chart, independent date windows, SHAP palette,
  //    outer bar-end labels, additivity, CSV/XLSX export
  // =========================================================================
  const memberContext = await browser.newContext();
  const member = await memberContext.newPage();
  const memberErrors = [];
  member.on('pageerror', (err) => memberErrors.push(String(err)));

  await mockSupabaseAuth(member, () => SESSION_A);
  await member.addInitScript(({ key, session }) => {
    if (!sessionStorage.getItem('e2e_seeded')) {
      sessionStorage.setItem('e2e_seeded', '1');
      localStorage.setItem(key, JSON.stringify(session));
    }
  }, { key: STORAGE_KEY, session: SESSION_A });

  const authHeaders = [];
  const trendQueries = [];
  let releaseDelayedAccountARequest = null;
  let delayNextAccountARecent = false;

  await mockApi(member, {
    championStale: false,
    leaderboardFail: false,
    onPrivateCall: (req) => authHeaders.push(req.headers().authorization),
    onTrendQuery: (url) => trendQueries.push(`${url.pathname}${url.search}`),
    shouldDelayAccountARecent: () => delayNextAccountARecent,
    registerDelayResolver: (resolve) => { releaseDelayedAccountARequest = resolve; },
  });

  await member.goto(app + '/dashboard');
  await member.getByTestId('public-total-predictions').filter({ hasText: '7,001' }).waitFor();
  await member.getByTestId('private-total-predictions').filter({ hasText: '2' }).waitFor({ timeout: 8000 });
  await member.getByRole('cell', { name: '95.0%' }).waitFor({ timeout: 8000 });
  await member.getByRole('cell', { name: 'Predicted non-PHA' }).waitFor();
  assert.ok(
    authHeaders.length > 0 && authHeaders.every((h) => h === `Bearer ${SESSION_A.access_token}`),
    'Expected Account A bearer token on all private requests'
  );

  // Initial session restore must NOT display a "Welcome back!" toast
  const welcomeCountOnRestore = await member.getByText('Welcome back!').count();
  assert.equal(welcomeCountOnRestore, 0, 'Initial session restoration must not trigger Welcome back toast');

  // Verify single-point overlapping personal chart renders visible SVG circle markers & integer Y-axis
  const privateChart = member.getByTestId('private-activity-chart');
  await privateChart.getByText(/Single-day record/i).waitFor();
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

  // Independent date-range switches: public 7d vs private 90d
  await member.getByTestId('public-activity-chart').getByRole('button', { name: '7d', exact: true }).click();
  await member.getByTestId('private-activity-chart').getByRole('button', { name: '90d', exact: true }).click();
  await member.waitForTimeout(250);
  assert.ok(trendQueries.includes('/dashboard/trends?days=7'), 'Expected independent public /dashboard/trends?days=7');
  assert.ok(trendQueries.includes('/dashboard/my/trends?days=90'), 'Expected independent private /dashboard/my/trends?days=90');

  // Verify repeated visibility changes & same-user storage events do NOT trigger Welcome back toast
  await member.evaluate(({ key, session }) => {
    window.dispatchEvent(new StorageEvent('storage', {
      key,
      oldValue: JSON.stringify(session),
      newValue: JSON.stringify(session),
      storageArea: localStorage,
    }));
    document.dispatchEvent(new Event('visibilitychange'));
  }, { key: STORAGE_KEY, session: SESSION_A });
  await member.waitForTimeout(300);
  assert.equal(await member.getByText('Welcome back!').count(), 0, 'Tab visibility / duplicate session events must not trigger Welcome back toast');

  // Private CSV formula neutralization + scientific terminology + XLSX magic bytes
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
  console.log('PASS 2: session restore, single-point overlapping chart, independent windows, exports');

  // =========================================================================
  // 3. SHAP palette (cyan negative, red/pink positive), direction, bar-end
  //    label placement, human-readable names & additivity verification
  // =========================================================================
  await member.goto(app + '/predict');
  await member.getByRole('button', { name: 'Run Prediction' }).click();
  await member.getByTestId('prediction-outcome').filter({ hasText: 'Predicted PHA' }).waitFor({ timeout: 8000 });
  await member.getByTestId('shap-additivity-badge').filter({ hasText: 'Additivity verified' }).waitFor();

  // Wait for framer-motion bar animation to settle
  await member.waitForTimeout(600);

  // Confirm human-readable names rendered and raw snake_case absent
  const shapText = await member.getByTestId('shap-bars').innerText();
  assert.match(shapText, /Absolute Magnitude \(H\)/);
  assert.match(shapText, /Miss Distance \(km\)/);
  assert.match(shapText, /Orbiting Body: Earth/);
  assert.doesNotMatch(shapText, /absolute_magnitude_h/);
  assert.doesNotMatch(shapText, /miss_distance_km/);

  const shapGeom = await member.evaluate(() => {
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
  assert.ok(shapGeom, 'Expected SHAP bars and value labels to be rendered');
  assert.equal(shapGeom.negDir, 'negative');
  assert.equal(shapGeom.posDir, 'positive');
  // Restored palette: cyan --primary (#5ac8fa = rgb(90, 200, 250)) and red/pink --hazard-red (#ff5470 = rgb(255, 84, 112))
  assert.equal(shapGeom.negBg, 'rgb(90, 200, 250)', `Expected negative SHAP bar cyan rgb(90, 200, 250), got ${shapGeom.negBg}`);
  assert.equal(shapGeom.posBg, 'rgb(255, 84, 112)', `Expected positive SHAP bar red/pink rgb(255, 84, 112), got ${shapGeom.posBg}`);
  // Outer bar-end label placement: negative value sits LEFT of negative bar; positive value sits RIGHT of positive bar
  assert.ok(
    shapGeom.negValRect.right <= shapGeom.negBarRect.left + 2,
    `Expected negative label at outer left bar end (label.right=${shapGeom.negValRect.right}, bar.left=${shapGeom.negBarRect.left})`
  );
  assert.ok(
    shapGeom.posValRect.left >= shapGeom.posBarRect.right - 2,
    `Expected positive label at outer right bar end (label.left=${shapGeom.posValRect.left}, bar.right=${shapGeom.posBarRect.right})`
  );
  console.log('PASS 3: SHAP palette, signed direction, outer bar-end labels, readable names, additivity');

  // =========================================================================
  // 4. Late-response isolation across Account A -> Account B switch,
  //    logout clearing private state, and Account A re-authentication recovery
  // =========================================================================
  await member.goto(app + '/dashboard');
  await member.getByTestId('private-total-predictions').filter({ hasText: '2' }).waitFor();

  // Trigger a manual private refresh for Account A whose /dashboard/recent response is held open
  delayNextAccountARecent = true;
  await member.getByRole('button', { name: 'Refresh Private' }).click();
  await member.waitForTimeout(150);
  delayNextAccountARecent = false;

  // Before Account A's delayed response arrives, switch authenticated identity to Account B in-place
  await member.evaluate(({ key, sessionA, sessionB }) => {
    localStorage.setItem(key, JSON.stringify(sessionB));
    window.dispatchEvent(new StorageEvent('storage', {
      key,
      oldValue: JSON.stringify(sessionA),
      newValue: JSON.stringify(sessionB),
      storageArea: localStorage,
    }));
  }, { key: STORAGE_KEY, sessionA: SESSION_A, sessionB: SESSION_B });

  // Account B's personal analytics must load immediately in the same SPA instance
  await member.getByTestId('private-total-predictions').filter({ hasText: '5' }).waitFor({ timeout: 8000 });
  await member.getByRole('cell', { name: '88.0%' }).waitFor({ timeout: 8000 });

  // Release Account A's late response now — it MUST be discarded and NEVER repopulate Account B's UI!
  assert.equal(typeof releaseDelayedAccountARequest, 'function', 'Expected Account A request to still be in-flight');
  releaseDelayedAccountARequest();
  releaseDelayedAccountARequest = null;
  await member.waitForTimeout(300);

  assert.equal(await member.getByTestId('private-total-predictions').innerText(), '5');
  await member.getByRole('cell', { name: '88.0%' }).waitFor();
  await member.getByRole('cell', { name: 'Predicted PHA' }).waitFor();
  assert.equal(await member.getByRole('cell', { name: '95.0%' }).count(), 0, 'Late Account A response leaked into Account B state!');

  // Logout via Profile -> Sign Out -> private state immediately cleared while public analytics remain intact
  await member.goto(app + '/profile');
  await member.getByRole('button', { name: 'Sign Out' }).click();
  await member.waitForURL('**/login', { timeout: 8000 });
  await member.goto(app + '/dashboard');
  await member.getByTestId('public-total-predictions').filter({ hasText: '7,001' }).waitFor();
  await member.getByText('Sign in to view your private prediction history.').waitFor();
  assert.equal(await member.getByTestId('private-total-predictions').count(), 0, 'Private metrics must be cleared after logout');

  // Re-authenticate as Account A -> persistent historical records restored cleanly
  await member.evaluate(({ key, sessionA }) => {
    localStorage.setItem(key, JSON.stringify(sessionA));
  }, { key: STORAGE_KEY, sessionA: SESSION_A });
  await member.goto(app + '/dashboard');
  await member.getByTestId('private-total-predictions').filter({ hasText: '2' }).waitFor({ timeout: 8000 });
  await member.getByRole('cell', { name: '95.0%' }).waitFor();

  assert.deepEqual(memberErrors, [], 'Expected zero uncaught page errors in authenticated lifecycle tests');
  await memberContext.close();
  console.log('PASS 4: account switching, late-response isolation, logout purge, and re-auth restoration');
} finally {
  await browser.close();
}

async function mockSupabaseAuth(page, getActiveSession) {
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
      await route.fulfill({ status: 200, headers, json: getActiveSession() });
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
    onPrivateCall = () => {},
    onTrendQuery = () => {},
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

    if (url.pathname === '/predict') {
      // Exact probability-space SHAP additivity:
      // base_value (0.50) + (0.24 - 0.18 + 0.12 + 0.04 + 0.02 + 0.00) = 0.74 == pha_probability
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
      onPrivateCall(route.request());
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
      onPrivateCall(route.request());
      onTrendQuery(url);
      if (authHeader.includes('account-b')) {
        await route.fulfill({
          headers: baseHeaders,
          json: [{ date: '2026-12-21', total: 5, hazardous: 4, anomalies: 1 }],
        });
      } else {
        // Single-point overlapping series (total == hazardous == anomalies == 2)
        await route.fulfill({
          headers: baseHeaders,
          json: [{ date: '2026-12-21', total: 2, hazardous: 2, anomalies: 2 }],
        });
      }
      return;
    }

    if (url.pathname === '/dashboard/recent') {
      onPrivateCall(route.request());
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
